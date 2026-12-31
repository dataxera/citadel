// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

package client

import (
	"context"
	"fmt"
	"log"
	"net"
	"net/http"
	"strings"
	"time"

	"github.com/dataxera/citadel/tools/citadel-vpn/internal/config"
	"github.com/gorilla/websocket"
	"golang.zx2c4.com/wireguard/conn"
	"golang.zx2c4.com/wireguard/device"
	"golang.zx2c4.com/wireguard/tun"
)

// TunnelOptions controls client WebSocket tunneling behavior.
type TunnelOptions struct {
	LocalUDPAddr       string
	InsecureSkipVerify bool
}

// UpOptions controls automatic WireGuard interface bring-up via wg-quick.
type UpOptions struct {
	Interface          string
	LocalUDPAddr       string
	InsecureSkipVerify bool
}

// RunUDPRelay bridges a local WireGuard UDP socket over the authenticated binary WebSocket.
func RunUDPRelay(ctx context.Context, profile *config.Profile, opts TunnelOptions) error {
	return RunUDPRelayReady(ctx, profile, opts, nil)
}

// RunUDPRelayReady binds a local UDP socket, dials WSS, notifies readyCh with the bound
// local UDP address (e.g. "127.0.0.1:41234"), and relays packets until ctx is canceled.
func RunUDPRelayReady(ctx context.Context, profile *config.Profile, opts TunnelOptions, readyCh chan<- string) error {
	if opts.LocalUDPAddr == "" {
		opts.LocalUDPAddr = "127.0.0.1:51820"
	}

	tlsCfg, err := profile.BuildTLSConfig(opts.InsecureSkipVerify)
	if err != nil {
		return err
	}

	localAddr, err := net.ResolveUDPAddr("udp", opts.LocalUDPAddr)
	if err != nil {
		return fmt.Errorf("resolve local udp addr: %w", err)
	}
	udpConn, err := net.ListenUDP("udp", localAddr)
	if err != nil {
		return fmt.Errorf("listen udp %s: %w", opts.LocalUDPAddr, err)
	}
	defer udpConn.Close()

	dialer := websocket.Dialer{
		TLSClientConfig:  tlsCfg,
		HandshakeTimeout: 15 * time.Second,
	}
	headers := http.Header{}
	headers.Set("Authorization", "Bearer "+profile.Server.PeerToken)

	wsConn, resp, err := dialer.DialContext(ctx, profile.Server.URL, headers)
	if err != nil {
		if resp != nil {
			return fmt.Errorf("websocket dial failed (%s): %w", resp.Status, err)
		}
		return fmt.Errorf("websocket dial failed: %w", err)
	}
	defer wsConn.Close()

	boundAddr := udpConn.LocalAddr().String()
	log.Printf("connected to %s (local UDP bridge %s)", profile.Server.URL, boundAddr)
	if readyCh != nil {
		readyCh <- boundAddr
	}

	var peerAddr *net.UDPAddr
	errCh := make(chan error, 2)

	// Local UDP -> WebSocket binary frames
	go func() {
		buf := make([]byte, 2048)
		for {
			select {
			case <-ctx.Done():
				errCh <- nil
				return
			default:
			}
			_ = udpConn.SetReadDeadline(time.Now().Add(30 * time.Second))
			n, addr, err := udpConn.ReadFromUDP(buf)
			if err != nil {
				if ne, ok := err.(net.Error); ok && ne.Timeout() {
					continue
				}
				errCh <- err
				return
			}
			peerAddr = addr
			if err := wsConn.WriteMessage(websocket.BinaryMessage, buf[:n]); err != nil {
				errCh <- err
				return
			}
		}
	}()

	// WebSocket binary frames -> Local UDP
	go func() {
		for {
			select {
			case <-ctx.Done():
				errCh <- nil
				return
			default:
			}
			msgType, data, err := wsConn.ReadMessage()
			if err != nil {
				errCh <- err
				return
			}
			if msgType != websocket.BinaryMessage || peerAddr == nil {
				continue
			}
			if _, err := udpConn.WriteToUDP(data, peerAddr); err != nil {
				errCh <- err
				return
			}
		}
	}()

	select {
	case <-ctx.Done():
		return nil
	case err := <-errCh:
		return err
	}
}

// RunUp starts the WSS relay on an ephemeral loopback port, creates an embedded
// wireguard-go TUN interface (zero wg-quick dependency), configures IP and routes,
// and cleanly tears it down on shutdown.
func RunUp(ctx context.Context, profile *config.Profile, opts UpOptions) error {
	const mtu = 1420

	iface := opts.Interface
	if iface == "" {
		iface = config.SanitizeInterfaceName(profile.Project)
	}
	localUDP := opts.LocalUDPAddr
	if localUDP == "" {
		localUDP = "127.0.0.1:0"
	}

	privHex, err := config.Base64KeyToHex(profile.WireGuard.PrivateKey)
	if err != nil {
		return fmt.Errorf("client private_key: %w", err)
	}
	pubHex, err := config.Base64KeyToHex(profile.WireGuard.ServerPublicKey)
	if err != nil {
		return fmt.Errorf("server_public_key: %w", err)
	}
	pskHex := ""
	if profile.WireGuard.PresharedKey != "" {
		pskHex, err = config.Base64KeyToHex(profile.WireGuard.PresharedKey)
		if err != nil {
			return fmt.Errorf("preshared_key: %w", err)
		}
	}

	relayCtx, cancelRelay := context.WithCancel(ctx)
	defer cancelRelay()

	readyCh := make(chan string, 1)
	relayErrCh := make(chan error, 1)
	go func() {
		relayErrCh <- RunUDPRelayReady(relayCtx, profile, TunnelOptions{
			LocalUDPAddr:       localUDP,
			InsecureSkipVerify: opts.InsecureSkipVerify,
		}, readyCh)
	}()

	var boundEndpoint string
	select {
	case boundEndpoint = <-readyCh:
	case err := <-relayErrCh:
		return err
	case <-ctx.Done():
		return nil
	}

	tunDev, err := tun.CreateTUN(iface, mtu)
	if err != nil {
		return fmt.Errorf("create TUN interface %s (run with sudo?): %w", iface, err)
	}
	actualName, err := tunDev.Name()
	if err != nil {
		actualName = iface
	}

	dev := device.NewDevice(tunDev, conn.NewDefaultBind(), device.NewLogger(device.LogLevelError, "(wireguard) "))
	defer func() {
		log.Printf("bringing down WireGuard interface %s ...", actualName)
		revertSplitDNS(actualName)
		dev.Close()
	}()

	var uapi strings.Builder
	fmt.Fprintf(&uapi, "private_key=%s\n", privHex)
	fmt.Fprintf(&uapi, "public_key=%s\n", pubHex)
	if pskHex != "" {
		fmt.Fprintf(&uapi, "preshared_key=%s\n", pskHex)
	}
	fmt.Fprintf(&uapi, "endpoint=%s\n", boundEndpoint)
	keepalive := profile.WireGuard.PersistentKeepalive
	if keepalive <= 0 {
		keepalive = 25
	}
	fmt.Fprintf(&uapi, "persistent_keepalive_interval=%d\n", keepalive)
	for _, cidr := range profile.WireGuard.AllowedIPs {
		fmt.Fprintf(&uapi, "allowed_ip=%s\n", strings.TrimSpace(cidr))
	}

	if err := dev.IpcSet(uapi.String()); err != nil {
		return fmt.Errorf("configure embedded wireguard device: %w", err)
	}
	if err := dev.Up(); err != nil {
		return fmt.Errorf("bring up embedded wireguard device: %w", err)
	}

	if err := configureTunInterface(actualName, profile.WireGuard.Address, profile.WireGuard.AllowedIPs, profile.WireGuard.DNS, profile.WireGuard.SearchDomains, mtu); err != nil {
		return err
	}

	log.Printf("WireGuard interface %s is up (embedded wireguard-go, tunnel %s). Routes: %s", actualName, profile.WireGuard.Address, strings.Join(profile.WireGuard.AllowedIPs, ", "))
	if len(profile.WireGuard.DNS) > 0 {
		log.Printf("cluster DNS: %s (search: %s)", strings.Join(profile.WireGuard.DNS, ", "), strings.Join(profile.WireGuard.SearchDomains, ", "))
	}
	log.Printf("Press Ctrl+C to disconnect.")

	select {
	case <-ctx.Done():
		return nil
	case err := <-relayErrCh:
		return err
	}
}
