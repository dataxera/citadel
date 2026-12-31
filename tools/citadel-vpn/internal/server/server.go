// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

package server

import (
	"context"
	"errors"
	"encoding/json"
	"log"
	"net"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"
	"fmt"

	"github.com/dataxera/citadel/tools/citadel-vpn/internal/wsproto"
	"github.com/gorilla/websocket"
)

// Bundle mirrors the JSON payload stored in citadel-wireguard-config Secret.
type Bundle struct {
	WgConf       string                           `json:"wg0.conf"`
	WSPathPrefix string                           `json:"ws_path_prefix"`
	Tokens       map[string]wsproto.PeerTokenMeta `json:"tokens"`
	UpdatedAt    string                           `json:"updated_at"`
}

// Options configures the citadel-vpn server runtime.
type Options struct {
	ConfigPath string
	ListenAddr string
	WGTarget   string
	Interface  string
}

type activeSession struct {
	tokenHash string
	conn      *websocket.Conn
	cancel    context.CancelFunc
}

// Server terminates authenticated WebSocket binary frames and bridges them to
// an embedded userspace wireguard-go + gVisor netstack forwarder.
type Server struct {
	opts     Options
	upgrader websocket.Upgrader

	mu           sync.RWMutex
	wsPathPrefix string
	tokens       map[string]wsproto.PeerTokenMeta
	sessions     map[*activeSession]struct{}
	wg           *userspaceWG
	lastUpdated  string
}

// New constructs a Server instance.
func New(opts Options) *Server {
	if opts.Interface == "" {
		opts.Interface = "wg0"
	}
	return &Server{
		opts: opts,
		upgrader: websocket.Upgrader{
			ReadBufferSize:  4096,
			WriteBufferSize: 4096,
			CheckOrigin:     func(_ *http.Request) bool { return true },
		},
		tokens:   make(map[string]wsproto.PeerTokenMeta),
		sessions: make(map[*activeSession]struct{}),
	}
}

// Run loads the initial Secret bundle, starts the hot-reload watcher, and serves HTTP/WS.
func (s *Server) Run(ctx context.Context) error {
	if err := s.reloadConfig(); err != nil {
		return fmt.Errorf("initial config load failed: %w", err)
	}
	defer func() {
		s.mu.Lock()
		if s.wg != nil {
			s.wg.Close()
			s.wg = nil
		}
		s.mu.Unlock()
	}()

	go s.watchConfig(ctx)

	mux := http.NewServeMux()
	mux.HandleFunc("/healthz", s.handleHealthz)
	mux.HandleFunc("/", s.handleTunnel)

	httpSrv := &http.Server{
		Addr:              s.opts.ListenAddr,
		Handler:           mux,
		ReadHeaderTimeout: 10 * time.Second,
	}

	go func() {
		<-ctx.Done()
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = httpSrv.Shutdown(shutdownCtx)
	}()

	log.Printf("citadel-vpn userspace server listening on %s (wg target %s)", s.opts.ListenAddr, s.opts.WGTarget)
	err := httpSrv.ListenAndServe()
	if errors.Is(err, http.ErrServerClosed) {
		return nil
	}
	return err
}

func (s *Server) handleHealthz(w http.ResponseWriter, _ *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write([]byte(`{"status":"ok"}`))
}

func (s *Server) handleTunnel(w http.ResponseWriter, r *http.Request) {
	s.mu.RLock()
	prefix := s.wsPathPrefix
	tokens := s.tokens
	s.mu.RUnlock()

	expectedPath := "/" + strings.Trim(prefix, "/") + "/ws"
	if prefix == "" || r.URL.Path != expectedPath {
		http.NotFound(w, r)
		return
	}

	rawToken := wsproto.ExtractBearerToken(r.Header.Get("Authorization"))
	tokenHash, meta, ok := wsproto.ValidatePeerToken(rawToken, tokens, time.Now().UTC())
	if !ok {
		http.Error(w, "Unauthorized", http.StatusUnauthorized)
		return
	}

	wsConn, err := s.upgrader.Upgrade(w, r, nil)
	if err != nil {
		log.Printf("websocket upgrade failed for peer %s: %v", meta.PeerName, err)
		return
	}
	defer wsConn.Close()

	udpAddr, err := net.ResolveUDPAddr("udp", s.opts.WGTarget)
	if err != nil {
		log.Printf("resolve wg target failed: %v", err)
		return
	}
	udpConn, err := net.DialUDP("udp", nil, udpAddr)
	if err != nil {
		log.Printf("dial wg target %s failed: %v", s.opts.WGTarget, err)
		return
	}
	defer udpConn.Close()

	sessCtx, cancel := context.WithCancel(r.Context())
	defer cancel()
	sess := &activeSession{
		tokenHash: tokenHash,
		conn:      wsConn,
		cancel:    cancel,
	}
	s.registerSession(sess)
	defer s.unregisterSession(sess)

	log.Printf("peer connected: %s (%s) remote=%s path=%s", meta.PeerName, meta.AssignedIP, r.RemoteAddr, r.URL.Path)
	defer log.Printf("peer disconnected: %s (%s)", meta.PeerName, meta.AssignedIP)

	// UDP -> WebSocket binary frames
	go func() {
		buf := make([]byte, 2048)
		var totalPkts uint64
		for {
			select {
			case <-sessCtx.Done():
				if isDebugEnabled() {
					log.Printf("peer %s udp->ws stopped: context done (pkts=%d)", meta.PeerName, totalPkts)
				}
				return
			default:
			}
			_ = udpConn.SetReadDeadline(time.Now().Add(30 * time.Second))
			n, err := udpConn.Read(buf)
			if err != nil {
				if ne, ok := err.(net.Error); ok && ne.Timeout() {
					continue
				}
				log.Printf("peer %s udp->ws read error: %v (pkts=%d)", meta.PeerName, err, totalPkts)
				cancel()
				return
			}
			totalPkts++
			if err := wsConn.WriteMessage(websocket.BinaryMessage, buf[:n]); err != nil {
				if isDebugEnabled() {
					log.Printf("peer %s udp->ws write error: %v (pkts=%d)", meta.PeerName, err, totalPkts)
				}
				cancel()
				return
			}
		}
	}()

	// WebSocket binary frames -> UDP
	var wsPkts uint64
	for {
		select {
		case <-sessCtx.Done():
			if isDebugEnabled() {
				log.Printf("peer %s ws->udp stopped: context done (pkts=%d)", meta.PeerName, wsPkts)
			}
			return
		default:
		}
		msgType, data, err := wsConn.ReadMessage()
		if err != nil {
			if isDebugEnabled() {
				log.Printf("peer %s ws->udp read error: %v (pkts=%d)", meta.PeerName, err, wsPkts)
			}
			return
		}
		if msgType != websocket.BinaryMessage {
			continue
		}
		wsPkts++
		if _, err := udpConn.Write(data); err != nil {
			log.Printf("peer %s ws->udp write error: %v (pkts=%d)", meta.PeerName, err, wsPkts)
			return
		}
	}
}

func (s *Server) registerSession(sess *activeSession) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.sessions[sess] = struct{}{}
}

func (s *Server) unregisterSession(sess *activeSession) {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.sessions, sess)
}

func (s *Server) watchConfig(ctx context.Context) {
	ticker := time.NewTicker(3 * time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			if err := s.reloadConfig(); err != nil {
				log.Printf("warning: reload config failed: %v", err)
			}
		}
	}
}

func (s *Server) reloadConfig() error {
	raw, err := os.ReadFile(s.opts.ConfigPath)
	if err != nil {
		return err
	}
	var bundle Bundle
	if err := json.Unmarshal(raw, &bundle); err != nil {
		return err
	}

	s.mu.RLock()
	unchanged := s.wg != nil && bundle.UpdatedAt != "" && bundle.UpdatedAt == s.lastUpdated
	existingWG := s.wg
	s.mu.RUnlock()
	if unchanged {
		return nil
	}

	uapi, err := wgConfToUAPI(bundle.WgConf)
	if err != nil {
		return err
	}

	var createdWG *userspaceWG
	if existingWG == nil {
		createdWG, err = newUserspaceWG(uapi)
		if err != nil {
			return err
		}
	} else if err := existingWG.Reload(uapi); err != nil {
		return err
	}

	now := time.Now().UTC()
	var evicted []*activeSession

	s.mu.Lock()
	if createdWG != nil {
		s.wg = createdWG
	}
	s.wsPathPrefix = bundle.WSPathPrefix
	s.tokens = bundle.Tokens
	s.lastUpdated = bundle.UpdatedAt
	for sess := range s.sessions {
		meta, exists := bundle.Tokens[sess.tokenHash]
		if !exists {
			evicted = append(evicted, sess)
			continue
		}
		if meta.ExpiresAt != "" {
			if exp, err := time.Parse(time.RFC3339, meta.ExpiresAt); err != nil || !exp.After(now) {
				evicted = append(evicted, sess)
			}
		}
	}
	s.mu.Unlock()

	for _, sess := range evicted {
		log.Printf("evicting revoked/expired peer session")
		sess.cancel()
		_ = sess.conn.Close()
	}
	return nil
}
