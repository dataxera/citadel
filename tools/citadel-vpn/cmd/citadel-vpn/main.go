// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"os"
	"os/signal"
	"strings"
	"syscall"

	"github.com/dataxera/citadel/tools/citadel-vpn/internal/client"
	"github.com/dataxera/citadel/tools/citadel-vpn/internal/config"
	"github.com/dataxera/citadel/tools/citadel-vpn/internal/server"
)

const version = "0.2.0"

type stringSliceFlag []string

func (s *stringSliceFlag) String() string { return strings.Join(*s, ",") }
func (s *stringSliceFlag) Set(v string) error {
	*s = append(*s, v)
	return nil
}

func main() {
	if len(os.Args) < 2 {
		printUsage()
		os.Exit(2)
	}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	switch os.Args[1] {
	case "version":
		fmt.Printf("citadel-vpn %s\n", version)
	case "server":
		fs := flag.NewFlagSet("server", flag.ExitOnError)
		cfgPath := fs.String("config", "/etc/citadel-wireguard/config.json", "Path to WireGuard JSON bundle")
		listenAddr := fs.String("listen", "0.0.0.0:8080", "HTTP/WebSocket listen address")
		wgTarget := fs.String("wg-target", "127.0.0.1:51820", "Local WireGuard UDP target address")
		iface := fs.String("interface", "wg0", "WireGuard interface name")
		_ = fs.Parse(os.Args[2:])

		srv := server.New(server.Options{
			ConfigPath: *cfgPath,
			ListenAddr: *listenAddr,
			WGTarget:   *wgTarget,
			Interface:  *iface,
		})
		if err := srv.Run(ctx); err != nil {
			log.Fatalf("server error: %v", err)
		}
	case "up":
		fs := flag.NewFlagSet("up", flag.ExitOnError)
		iface := fs.String("interface", "", "WireGuard interface name (default: wg-<project>)")
		localUDP := fs.String("local-udp", "127.0.0.1:0", "Local UDP address for WSS relay")
		insecure := fs.Bool("insecure", false, "Skip TLS certificate verification")
		_ = fs.Parse(os.Args[2:])
		if fs.NArg() < 1 {
			log.Fatalf("usage: citadel-vpn up [flags] <profile.citadel-vpn.yaml>")
		}
		profile, err := config.LoadProfile(fs.Arg(0))
		if err != nil {
			log.Fatalf("failed to load profile: %v", err)
		}
		log.Printf("starting tunnel for project %q (peer %q)", profile.Project, profile.Peer)
		if err := client.RunUp(ctx, profile, client.UpOptions{
			Interface:          *iface,
			LocalUDPAddr:       *localUDP,
			InsecureSkipVerify: *insecure,
		}); err != nil {
			log.Fatalf("tunnel error: %v", err)
		}
	case "proxy":
		fs := flag.NewFlagSet("proxy", flag.ExitOnError)
		socks5 := fs.String("socks5", "127.0.0.1:1080", "SOCKS5 listen address (empty to disable)")
		var rawForwards stringSliceFlag
		fs.Var(&rawForwards, "L", "Port forward local_port:remote_host:remote_port (repeatable)")
		insecure := fs.Bool("insecure", false, "Skip TLS certificate verification")
		_ = fs.Parse(os.Args[2:])
		if fs.NArg() < 1 {
			log.Fatalf("usage: citadel-vpn proxy [flags] <profile.citadel-vpn.yaml>")
		}
		var forwards []client.PortForward
		for _, spec := range rawForwards {
			fwd, err := client.ParsePortForward(spec)
			if err != nil {
				log.Fatalf("invalid -L flag: %v", err)
			}
			forwards = append(forwards, fwd)
		}
		profile, err := config.LoadProfile(fs.Arg(0))
		if err != nil {
			log.Fatalf("failed to load profile: %v", err)
		}
		log.Printf("starting rootless userspace proxy for project %q (peer %q)", profile.Project, profile.Peer)
		if err := client.RunProxy(ctx, profile, client.ProxyOptions{
			Socks5Addr:         *socks5,
			Forwards:           forwards,
			InsecureSkipVerify: *insecure,
		}); err != nil {
			log.Fatalf("proxy error: %v", err)
		}
	default:
		printUsage()
		os.Exit(2)
	}
}

func printUsage() {
	fmt.Fprintf(os.Stderr, `citadel-vpn %s - WireGuard over HTTPS/WSS tunnel for Citadel projects

Usage:
  citadel-vpn up     [--interface name] [--insecure] <profile.citadel-vpn.yaml>
  citadel-vpn proxy  [--socks5 addr] [-L local_port:host:remote_port]... [--insecure] <profile.citadel-vpn.yaml>
  citadel-vpn server [--config path] [--listen addr] [--wg-target addr]
  citadel-vpn version
`, version)
}
