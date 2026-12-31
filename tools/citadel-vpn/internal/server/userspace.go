// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

package server

import (
	"context"
	"fmt"
	"io"
	"log"
	"net"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/dataxera/citadel/tools/citadel-vpn/internal/config"
	"golang.zx2c4.com/wireguard/conn"
	"golang.zx2c4.com/wireguard/device"
	"golang.zx2c4.com/wireguard/tun"
	"gvisor.dev/gvisor/pkg/buffer"
	"gvisor.dev/gvisor/pkg/tcpip"
	"gvisor.dev/gvisor/pkg/tcpip/adapters/gonet"
	"gvisor.dev/gvisor/pkg/tcpip/header"
	"gvisor.dev/gvisor/pkg/tcpip/link/channel"
	"gvisor.dev/gvisor/pkg/tcpip/network/ipv4"
	"gvisor.dev/gvisor/pkg/tcpip/stack"
	"gvisor.dev/gvisor/pkg/tcpip/transport/icmp"
	"gvisor.dev/gvisor/pkg/tcpip/transport/tcp"
	"gvisor.dev/gvisor/pkg/tcpip/transport/udp"
	"gvisor.dev/gvisor/pkg/waiter"
)

const (
	userspaceMTU = 1370
	defaultNICID = 1
)

func isDebugEnabled() bool {
	switch strings.ToLower(strings.TrimSpace(os.Getenv("CITADEL_VPN_DEBUG"))) {
	case "1", "true", "yes", "debug":
		return true
	default:
		return false
	}
}

// wgConfToUAPI converts a standard wg0.conf string into wireguard-go UAPI commands
// with replace_peers=true for atomic zero-downtime peer reloads.
func wgConfToUAPI(wgConf string) (string, error) {
	var b strings.Builder
	var section string

	for _, raw := range strings.Split(wgConf, "\n") {
		line := strings.TrimSpace(raw)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		if strings.EqualFold(line, "[Interface]") {
			section = "interface"
			continue
		}
		if strings.EqualFold(line, "[Peer]") {
			if section != "peer" {
				b.WriteString("replace_peers=true\n")
			}
			section = "peer"
			continue
		}
		k, v, ok := strings.Cut(line, "=")
		if !ok {
			continue
		}
		key := strings.ToLower(strings.TrimSpace(k))
		val := strings.TrimSpace(v)

		switch section {
		case "interface":
			switch key {
			case "privatekey":
				hexKey, err := config.Base64KeyToHex(val)
				if err != nil {
					return "", fmt.Errorf("invalid interface PrivateKey: %w", err)
				}
				fmt.Fprintf(&b, "private_key=%s\n", hexKey)
			case "listenport":
				fmt.Fprintf(&b, "listen_port=%s\n", val)
			}
		case "peer":
			switch key {
			case "publickey":
				hexKey, err := config.Base64KeyToHex(val)
				if err != nil {
					return "", fmt.Errorf("invalid peer PublicKey: %w", err)
				}
				fmt.Fprintf(&b, "public_key=%s\n", hexKey)
			case "presharedkey":
				hexKey, err := config.Base64KeyToHex(val)
				if err != nil {
					return "", fmt.Errorf("invalid peer PresharedKey: %w", err)
				}
				fmt.Fprintf(&b, "preshared_key=%s\n", hexKey)
			case "allowedips":
				for _, cidr := range strings.Split(val, ",") {
					if c := strings.TrimSpace(cidr); c != "" {
						fmt.Fprintf(&b, "allowed_ip=%s\n", c)
					}
				}
			}
		}
	}

	if section != "peer" {
		// Ensure removed peers are cleared even when the peer list becomes empty.
		b.WriteString("replace_peers=true\n")
	}
	return b.String(), nil
}

// userspaceWG wraps an embedded wireguard-go device attached to a gVisor netstack
// that transparently forwards all TCP/UDP connections via real pod sockets.
type userspaceWG struct {
	dev *device.Device
	tun *forwarderTUN
}

func newUserspaceWG(uapi string) (*userspaceWG, error) {
	ftun, err := newForwarderTUN(userspaceMTU)
	if err != nil {
		return nil, err
	}
	wgLogLevel := device.LogLevelError
	if isDebugEnabled() {
		wgLogLevel = device.LogLevelVerbose
	}
	dev := device.NewDevice(
		ftun,
		conn.NewDefaultBind(),
		device.NewLogger(wgLogLevel, "(wireguard) "),
	)
	if err := dev.IpcSet(uapi); err != nil {
		dev.Close()
		return nil, fmt.Errorf("configure userspace wireguard: %w", err)
	}
	if err := dev.Up(); err != nil {
		dev.Close()
		return nil, fmt.Errorf("bring up userspace wireguard: %w", err)
	}
	return &userspaceWG{dev: dev, tun: ftun}, nil
}

func (u *userspaceWG) Reload(uapi string) error {
	return u.dev.IpcSet(uapi)
}

func (u *userspaceWG) Close() {
	u.dev.Close()
}

type forwarderTUN struct {
	ep     *channel.Endpoint
	stk    *stack.Stack
	events chan tun.Event
	ctx    context.Context
	cancel context.CancelFunc
	mtu    int
}

func newForwarderTUN(mtu int) (*forwarderTUN, error) {
	ep := channel.New(512, uint32(mtu), "")
	stk := stack.New(stack.Options{
		NetworkProtocols: []stack.NetworkProtocolFactory{
			ipv4.NewProtocol,
		},
		TransportProtocols: []stack.TransportProtocolFactory{
			tcp.NewProtocol,
			udp.NewProtocol,
			icmp.NewProtocol4,
		},
	})

	if err := stk.CreateNIC(defaultNICID, ep); err != nil {
		return nil, fmt.Errorf("create gVisor NIC: %s", err)
	}
	// Accept packets for any destination IP (ClusterIPs, Pod IPs, CoreDNS) and reply with spoofing.
	if err := stk.SetPromiscuousMode(defaultNICID, true); err != nil {
		return nil, fmt.Errorf("enable promiscuous mode: %s", err)
	}
	if err := stk.SetSpoofing(defaultNICID, true); err != nil {
		return nil, fmt.Errorf("enable spoofing mode: %s", err)
	}
	stk.SetRouteTable([]tcpip.Route{
		{
			Destination: header.IPv4EmptySubnet,
			NIC:         defaultNICID,
		},
	})

	// Transparent TCP forwarder: opens a real pod socket so Cilium socket-LB translates ClusterIPs.
	tcpFwd := tcp.NewForwarder(stk, 0, 2048, func(r *tcp.ForwarderRequest) {
		id := r.ID()
		target := net.JoinHostPort(id.LocalAddress.String(), strconv.Itoa(int(id.LocalPort)))

		var wq waiter.Queue
		ep, err := r.CreateEndpoint(&wq)
		if err != nil {
			r.Complete(true)
			return
		}
		r.Complete(false)

		clientConn := gonet.NewTCPConn(&wq, ep)
		go func() {
			defer clientConn.Close()
			if isDebugEnabled() {
				log.Printf("tcp forward start -> %s", target)
			}
			remote, dialErr := net.DialTimeout("tcp", target, 10*time.Second)
			if dialErr != nil {
				log.Printf("tcp forward %s failed: %v", target, dialErr)
				return
			}
			defer remote.Close()
			bridgeConns(clientConn, remote)
		}()
	})
	stk.SetTransportProtocolHandler(tcp.ProtocolNumber, tcpFwd.HandlePacket)

	// Transparent UDP forwarder: opens a real pod socket so CoreDNS & UDP ClusterIPs work on Cilium.
	udpFwd := udp.NewForwarder(stk, func(r *udp.ForwarderRequest) {
		id := r.ID()
		target := net.JoinHostPort(id.LocalAddress.String(), strconv.Itoa(int(id.LocalPort)))

		var wq waiter.Queue
		ep, err := r.CreateEndpoint(&wq)
		if err != nil {
			return
		}
		clientConn := gonet.NewUDPConn(&wq, ep)
		go func() {
			defer clientConn.Close()
			if isDebugEnabled() {
				log.Printf("udp forward start -> %s", target)
			}
			remote, dialErr := net.DialTimeout("udp", target, 5*time.Second)
			if dialErr != nil {
				log.Printf("udp forward %s failed: %v", target, dialErr)
				return
			}
			defer remote.Close()

			done := make(chan struct{}, 2)
			go func() {
				buf := make([]byte, 4096)
				for {
					_ = clientConn.SetReadDeadline(time.Now().Add(30 * time.Second))
					n, err := clientConn.Read(buf)
					if err != nil {
						done <- struct{}{}
						return
					}
					if _, err := remote.Write(buf[:n]); err != nil {
						done <- struct{}{}
						return
					}
				}
			}()
			go func() {
				buf := make([]byte, 4096)
				for {
					_ = remote.SetReadDeadline(time.Now().Add(30 * time.Second))
					n, err := remote.Read(buf)
					if err != nil {
						done <- struct{}{}
						return
					}
					if _, err := clientConn.Write(buf[:n]); err != nil {
						done <- struct{}{}
						return
					}
				}
			}()
			<-done
		}()
	})
	stk.SetTransportProtocolHandler(udp.ProtocolNumber, udpFwd.HandlePacket)

	events := make(chan tun.Event, 4)
	events <- tun.EventUp
	ctx, cancel := context.WithCancel(context.Background())
	return &forwarderTUN{ep: ep, stk: stk, events: events, ctx: ctx, cancel: cancel, mtu: mtu}, nil
}

func (f *forwarderTUN) File() *os.File { return nil }

func (f *forwarderTUN) Read(bufs [][]byte, sizes []int, offset int) (int, error) {
	pkt := f.ep.ReadContext(f.ctx)
	if pkt == nil {
		return 0, os.ErrClosed
	}
	defer pkt.DecRef()
	view := pkt.ToView()
	defer view.Release()
	n, err := view.Read(bufs[0][offset:])
	sizes[0] = n
	return 1, err
}

func (f *forwarderTUN) Write(bufs [][]byte, offset int) (int, error) {
	for _, buf := range bufs {
		raw := buf[offset:]
		if len(raw) == 0 {
			continue
		}
		if raw[0]>>4 != 4 {
			continue
		}
		pkt := stack.NewPacketBuffer(stack.PacketBufferOptions{
			Payload: buffer.MakeWithData(raw),
		})
		f.ep.InjectInbound(header.IPv4ProtocolNumber, pkt)
		pkt.DecRef()
	}
	return len(bufs), nil
}

func (f *forwarderTUN) MTU() (int, error)    { return f.mtu, nil }
func (f *forwarderTUN) Name() (string, error)  { return "citadel-wg0", nil }
func (f *forwarderTUN) Events() <-chan tun.Event { return f.events }
func (f *forwarderTUN) BatchSize() int         { return 1 }

func (f *forwarderTUN) Close() error {
	f.cancel()
	f.ep.Close()
	f.stk.Close()
	close(f.events)
	return nil
}

func bridgeConns(a, b net.Conn) {
	done := make(chan struct{}, 2)
	go func() {
		_, _ = io.Copy(a, b)
		done <- struct{}{}
	}()
	go func() {
		_, _ = io.Copy(b, a)
		done <- struct{}{}
	}()
	<-done
}
