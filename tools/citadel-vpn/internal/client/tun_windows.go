// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

//go:build windows

package client

import (
	"fmt"
	"log"
	"net/netip"
	"os/exec"
	"strings"
)

const nrptComment = "Citadel VPN split-DNS"

func configureTunInterface(iface, address string, allowedIPs []string, dnsServers, searchDomains []string, mtu int) error {
	prefix, err := netip.ParsePrefix(address)
	if err != nil {
		return fmt.Errorf("invalid tunnel address %q: %w", address, err)
	}
	ipStr := prefix.Addr().String()
	mask := prefixToIPv4Mask(prefix.Bits())

	if out, err := exec.Command("netsh", "interface", "ipv4", "set", "address", fmt.Sprintf("name=%s", iface), "static", ipStr, mask).CombinedOutput(); err != nil {
		return fmt.Errorf("netsh set address failed: %w: %s", err, string(out))
	}
	_ = exec.Command("netsh", "interface", "ipv4", "set", "subinterface", iface, fmt.Sprintf("mtu=%d", mtu), "store=active").Run()

	for _, rawCIDR := range allowedIPs {
		cidr := strings.TrimSpace(rawCIDR)
		if cidr == "" {
			continue
		}
		if out, err := exec.Command("netsh", "interface", "ipv4", "add", "route", cidr, iface, "0.0.0.0", "store=active").CombinedOutput(); err != nil {
			log.Printf("warning: failed to add route %s on %s: %v: %s", cidr, iface, err, string(out))
		}
	}
	configureWindowsSplitDNS(dnsServers, searchDomains)
	return nil
}

func configureWindowsSplitDNS(dnsServers, searchDomains []string) {
	if len(dnsServers) == 0 {
		return
	}
	var namespaces []string
	seen := make(map[string]struct{})
	for _, d := range searchDomains {
		cleaned := strings.TrimSpace(strings.TrimPrefix(d, "~"))
		if cleaned == "" {
			continue
		}
		if !strings.HasPrefix(cleaned, ".") {
			cleaned = "." + cleaned
		}
		if _, ok := seen[cleaned]; !ok {
			seen[cleaned] = struct{}{}
			namespaces = append(namespaces, fmt.Sprintf("'%s'", cleaned))
		}
	}
	if len(namespaces) == 0 {
		namespaces = []string{"'.cluster.local'", "'.svc.cluster.local'"}
	}
	var nsQuoted []string
	for _, ns := range dnsServers {
		nsQuoted = append(nsQuoted, fmt.Sprintf("'%s'", strings.TrimSpace(ns)))
	}

	psScript := fmt.Sprintf(
		"Get-DnsClientNrptRule | Where-Object {$_.Comment -eq '%s'} | Remove-DnsClientNrptRule -Force -ErrorAction SilentlyContinue; "+
			"Add-DnsClientNrptRule -Namespace @(%s) -NameServers @(%s) -Comment '%s'",
		nrptComment,
		strings.Join(namespaces, ","),
		strings.Join(nsQuoted, ","),
		nrptComment,
	)
	if out, err := exec.Command("powershell", "-NoProfile", "-NonInteractive", "-Command", psScript).CombinedOutput(); err != nil {
		log.Printf("warning: failed to configure Windows NRPT split-DNS: %v: %s", err, string(out))
		return
	}
	log.Printf("split-DNS (NRPT) configured for %s -> %s", strings.Join(namespaces, ", "), strings.Join(dnsServers, ", "))
}

func revertSplitDNS(_ string) {
	psScript := fmt.Sprintf(
		"Get-DnsClientNrptRule | Where-Object {$_.Comment -eq '%s'} | Remove-DnsClientNrptRule -Force -ErrorAction SilentlyContinue",
		nrptComment,
	)
	_ = exec.Command("powershell", "-NoProfile", "-NonInteractive", "-Command", psScript).Run()
}

func prefixToIPv4Mask(bits int) string {
	var mask uint32
	if bits > 0 {
		mask = ^uint32(0) << (32 - bits)
	}
	return fmt.Sprintf("%d.%d.%d.%d", byte(mask>>24), byte(mask>>16), byte(mask>>8), byte(mask))
}
