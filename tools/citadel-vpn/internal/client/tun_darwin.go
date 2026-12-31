// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

//go:build darwin

package client

import (
	"fmt"
	"log"
	"net/netip"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

const resolverDir = "/etc/resolver"

var createdResolverFiles []string

func configureTunInterface(iface, address string, allowedIPs []string, dnsServers, searchDomains []string, mtu int) error {
	prefix, err := netip.ParsePrefix(address)
	if err != nil {
		return fmt.Errorf("invalid tunnel address %q: %w", address, err)
	}
	ipStr := prefix.Addr().String()

	if out, err := exec.Command("ifconfig", iface, "inet", ipStr, ipStr, "mtu", fmt.Sprintf("%d", mtu), "up").CombinedOutput(); err != nil {
		return fmt.Errorf("ifconfig %s failed: %w: %s", iface, err, string(out))
	}
	for _, cidr := range allowedIPs {
		if out, err := exec.Command("route", "-n", "add", "-net", strings.TrimSpace(cidr), "-interface", iface).CombinedOutput(); err != nil {
			// Fall back to change if route already exists.
			if chOut, chErr := exec.Command("route", "-n", "change", "-net", strings.TrimSpace(cidr), "-interface", iface).CombinedOutput(); chErr != nil {
				return fmt.Errorf("route add/change %s failed: %w: %s / %s", cidr, err, string(out), string(chOut))
			}
		}
	}
	configureDarwinSplitDNS(dnsServers, searchDomains)
	return nil
}

func configureDarwinSplitDNS(dnsServers, searchDomains []string) {
	if len(dnsServers) == 0 {
		return
	}
	if err := os.MkdirAll(resolverDir, 0o755); err != nil {
		log.Printf("warning: failed to create %s: %v", resolverDir, err)
		return
	}

	domains := uniqueCleanDomains(searchDomains)
	if len(domains) == 0 {
		domains = []string{"cluster.local", "svc.cluster.local"}
	}

	var body strings.Builder
	for _, ns := range dnsServers {
		fmt.Fprintf(&body, "nameserver %s\n", strings.TrimSpace(ns))
	}
	createdResolverFiles = nil
	for _, d := range domains {
		path := filepath.Join(resolverDir, d)
		if err := os.WriteFile(path, []byte(body.String()), 0o644); err != nil {
			log.Printf("warning: failed to write resolver %s: %v", path, err)
			continue
		}
		createdResolverFiles = append(createdResolverFiles, path)
	}
	if len(createdResolverFiles) > 0 {
		log.Printf("split-DNS configured in %s for %s -> %s", resolverDir, strings.Join(domains, ", "), strings.Join(dnsServers, ", "))
	}
}

func revertSplitDNS(_ string) {
	for _, path := range createdResolverFiles {
		_ = os.Remove(path)
	}
	createdResolverFiles = nil
}

func uniqueCleanDomains(domains []string) []string {
	seen := make(map[string]struct{})
	var out []string
	for _, d := range domains {
		cleaned := strings.TrimSpace(strings.TrimPrefix(d, "~"))
		cleaned = strings.TrimPrefix(cleaned, ".")
		if cleaned == "" {
			continue
		}
		if _, ok := seen[cleaned]; !ok {
			seen[cleaned] = struct{}{}
			out = append(out, cleaned)
		}
	}
	return out
}
