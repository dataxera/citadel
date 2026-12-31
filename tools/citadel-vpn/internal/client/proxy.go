// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

package client

import (
	"context"
	"encoding/binary"
	"fmt"
	"io"
	"log"
	"net"
	"net/netip"
	"strconv"
	"strings"

	"github.com/dataxera/citadel/tools/citadel-vpn/internal/config"
	"golang.zx2c4.com/wireguard/conn"
	"golang.zx2c4.com/wireguard/device"
	"golang.zx2c4.com/wireguard/tun/netstack"
)

// PortForward represents a local TCP port forward into the WireGuard tunnel.
type PortForward struct {
	LocalAddr  string
	RemoteAddr string
}

// ProxyOptions configures rootless userspace WireGuard proxy mode.
type ProxyOptions struct {
	Socks5Addr         string
	Forwards           []PortForward
	InsecureSkipVerify bool
}

// ParsePortForward parses "local_port:remote_host:remote_port" into a PortForward.
func ParsePortForward(spec string) (PortForward, error) {
	parts := strings.Split(strings.TrimSpace(spec), ":")
	if len(parts) != 3 {
		return PortForward{}, fmt.Errorf("invalid forward %q: expected local_port:remote_host:remote_port", spec)
	}
	localPort, err := strconv.Atoi(parts[0])
	if err != nil || localPort <= 0 || localPort > 65535 {
		return PortForward{}, fmt.Errorf("invalid local port %q", parts[0])
	}
	remotePort, err := strconv.Atoi(parts[2])
	if err != nil || remotePort <= 0 || remotePort > 65535 {
		return PortForward{}, fmt.Errorf("invalid remote port %q", parts[2])
	}
	if parts[1] == "" {
		return PortForward{}, fmt.Errorf("remote host cannot be empty in %q", spec)
	}
	return PortForward{
		LocalAddr:  fmt.Sprintf("127.0.0.1:%d", localPort),
		RemoteAddr: net.JoinHostPort(parts[1], strconv.Itoa(remotePort)),
	}, nil
}

// RunProxy starts a rootless userspace WireGuard tunnel (wireguard-go + gVisor netstack)
// over WSS and exposes a local SOCKS5 proxy plus optional TCP port forwards.
func RunProxy(ctx context.Context, profile *config.Profile, opts ProxyOptions) error {
	if opts.Socks5Addr == "" && len(opts.Forwards) == 0 {
		opts.Socks5Addr = "127.0.0.1:1080"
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

	localPrefix, err := netip.ParsePrefix(profile.WireGuard.Address)
	if err != nil {
		return fmt.Errorf("parse wireguard.address %q: %w", profile.WireGuard.Address, err)
	}
	var dnsAddrs []netip.Addr
	for _, raw := range profile.WireGuard.DNS {
		if addr, err := netip.ParseAddr(strings.TrimSpace(raw)); err == nil {
			dnsAddrs = append(dnsAddrs, addr)
		}
	}

	relayCtx, cancelRelay := context.WithCancel(ctx)
	defer cancelRelay()

	readyCh := make(chan string, 1)
	relayErrCh := make(chan error, 1)
	go func() {
		relayErrCh <- RunUDPRelayReady(relayCtx, profile, TunnelOptions{
			LocalUDPAddr:       "127.0.0.1:0",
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

	tun, tnet, err := netstack.CreateNetTUN([]netip.Addr{localPrefix.Addr()}, dnsAddrs, 1420)
	if err != nil {
		return fmt.Errorf("create userspace netstack TUN: %w", err)
	}

	dev := device.NewDevice(tun, conn.NewDefaultBind(), device.NewLogger(device.LogLevelError, "(wireguard) "))
	defer dev.Close()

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
		return fmt.Errorf("configure wireguard device: %w", err)
	}
	if err := dev.Up(); err != nil {
		return fmt.Errorf("bring up userspace wireguard device: %w", err)
	}

	errCh := make(chan error, 1+len(opts.Forwards))

	if opts.Socks5Addr != "" {
		go func() {
			errCh <- serveSocks5(ctx, opts.Socks5Addr, tnet)
		}()
	}

	for _, fwd := range opts.Forwards {
		f := fwd
		go func() {
			errCh <- servePortForward(ctx, f, tnet)
		}()
	}

	log.Printf("rootless proxy ready for project %q (no sudo required). Press Ctrl+C to stop.", profile.Project)

	select {
	case <-ctx.Done():
		return nil
	case err := <-relayErrCh:
		return err
	case err := <-errCh:
		return err
	}
}

func servePortForward(ctx context.Context, fwd PortForward, tnet *netstack.Net) error {
	ln, err := net.Listen("tcp", fwd.LocalAddr)
	if err != nil {
		return fmt.Errorf("listen forward %s: %w", fwd.LocalAddr, err)
	}
	defer ln.Close()
	go func() {
		<-ctx.Done()
		_ = ln.Close()
	}()
	log.Printf("forwarding %s -> %s (inside tunnel)", fwd.LocalAddr, fwd.RemoteAddr)

	for {
		clientConn, err := ln.Accept()
		if err != nil {
			if ctx.Err() != nil {
				return nil
			}
			return err
		}
		go func(c net.Conn) {
			defer c.Close()
			remote, err := tnet.DialContext(ctx, "tcp", fwd.RemoteAddr)
			if err != nil {
				log.Printf("forward dial %s failed: %v", fwd.RemoteAddr, err)
				return
			}
			defer remote.Close()
			bridgeBidirectional(c, remote)
		}(clientConn)
	}
}

func serveSocks5(ctx context.Context, listenAddr string, tnet *netstack.Net) error {
	ln, err := net.Listen("tcp", listenAddr)
	if err != nil {
		return fmt.Errorf("listen socks5 %s: %w", listenAddr, err)
	}
	defer ln.Close()
	go func() {
		<-ctx.Done()
		_ = ln.Close()
	}()
	log.Printf("SOCKS5 proxy listening on %s (resolves cluster DNS inside tunnel)", listenAddr)

	for {
		clientConn, err := ln.Accept()
		if err != nil {
			if ctx.Err() != nil {
				return nil
			}
			return err
		}
		go handleSocks5Conn(ctx, clientConn, tnet)
	}
}

func handleSocks5Conn(ctx context.Context, c net.Conn, tnet *netstack.Net) {
	defer c.Close()

	// Greeting: VER, NMETHODS, METHODS...
	header := make([]byte, 2)
	if _, err := io.ReadFull(c, header); err != nil || header[0] != 0x05 {
		return
	}
	methods := make([]byte, int(header[1]))
	if _, err := io.ReadFull(c, methods); err != nil {
		return
	}
	// Select NO AUTH (0x00).
	if _, err := c.Write([]byte{0x05, 0x00}); err != nil {
		return
	}

	// Request: VER, CMD, RSV, ATYP, DST.ADDR, DST.PORT
	req := make([]byte, 4)
	if _, err := io.ReadFull(c, req); err != nil || req[0] != 0x05 || req[1] != 0x01 {
		_, _ = c.Write([]byte{0x05, 0x07, 0x00, 0x01, 0, 0, 0, 0, 0, 0})
		return
	}

	var host string
	switch req[3] {
	case 0x01: // IPv4
		ip := make([]byte, 4)
		if _, err := io.ReadFull(c, ip); err != nil {
			return
		}
		host = net.IP(ip).String()
	case 0x03: // Domain name
		lenBuf := make([]byte, 1)
		if _, err := io.ReadFull(c, lenBuf); err != nil {
			return
		}
		name := make([]byte, int(lenBuf[0]))
		if _, err := io.ReadFull(c, name); err != nil {
			return
		}
		host = string(name)
	case 0x04: // IPv6
		ip := make([]byte, 16)
		if _, err := io.ReadFull(c, ip); err != nil {
			return
		}
		host = net.IP(ip).String()
	default:
		return
	}

	portBuf := make([]byte, 2)
	if _, err := io.ReadFull(c, portBuf); err != nil {
		return
	}
	port := binary.BigEndian.Uint16(portBuf)
	target := net.JoinHostPort(host, strconv.Itoa(int(port)))

	remote, err := tnet.DialContext(ctx, "tcp", target)
	if err != nil {
		_, _ = c.Write([]byte{0x05, 0x04, 0x00, 0x01, 0, 0, 0, 0, 0, 0})
		return
	}
	defer remote.Close()

	// Success reply
	if _, err := c.Write([]byte{0x05, 0x00, 0x00, 0x01, 0, 0, 0, 0, 0, 0}); err != nil {
		return
	}
	bridgeBidirectional(c, remote)
}

func bridgeBidirectional(a, b net.Conn) {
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
