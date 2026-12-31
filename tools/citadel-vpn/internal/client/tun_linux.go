// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

//go:build linux

package client

import (
	"fmt"
	"log"
	"os/exec"
	"strings"
)

func configureTunInterface(iface, address string, allowedIPs []string, dnsServers, searchDomains []string, mtu int) error {
	if out, err := exec.Command("ip", "addr", "replace", address, "dev", iface).CombinedOutput(); err != nil {
		return fmt.Errorf("ip addr replace failed: %w: %s", err, string(out))
	}
	if out, err := exec.Command("ip", "link", "set", "mtu", fmt.Sprintf("%d", mtu), "up", "dev", iface).CombinedOutput(); err != nil {
		return fmt.Errorf("ip link set up failed: %w: %s", err, string(out))
	}
	for _, cidr := range allowedIPs {
		if out, err := exec.Command("ip", "route", "replace", cidr, "dev", iface).CombinedOutput(); err != nil {
			return fmt.Errorf("ip route replace %s failed: %w: %s", cidr, err, string(out))
		}
	}
	configureSplitDNS(iface, dnsServers, searchDomains)
	return nil
}

func configureSplitDNS(iface string, dnsServers, searchDomains []string) {
	if len(dnsServers) == 0 {
		return
	}
	if _, err := exec.LookPath("resolvectl"); err != nil {
		log.Printf("warning: resolvectl not found; configure DNS manually (%s for %s)", strings.Join(dnsServers, ", "), strings.Join(searchDomains, ", "))
		return
	}

	dnsArgs := append([]string{"dns", iface}, dnsServers...)
	if out, err := exec.Command("resolvectl", dnsArgs...).CombinedOutput(); err != nil {
		log.Printf("warning: resolvectl dns failed: %v: %s", err, string(out))
		return
	}

	// Route matching Kubernetes domains only (~domain) to CoreDNS without hijacking internet DNS.
	var routeDomains []string
	for _, d := range searchDomains {
		cleaned := strings.TrimSpace(strings.TrimPrefix(d, "~"))
		if cleaned != "" {
			routeDomains = append(routeDomains, "~"+cleaned)
		}
	}
	if len(routeDomains) == 0 {
		routeDomains = []string{"~cluster.local", "~svc.cluster.local"}
	}
	domArgs := append([]string{"domain", iface}, routeDomains...)
	if out, err := exec.Command("resolvectl", domArgs...).CombinedOutput(); err != nil {
		log.Printf("warning: resolvectl domain failed: %v: %s", err, string(out))
		return
	}
	_ = exec.Command("resolvectl", "default-route", iface, "no").Run()
	log.Printf("split-DNS configured on %s: %s -> %s", iface, strings.Join(routeDomains, ", "), strings.Join(dnsServers, ", "))
}

func revertSplitDNS(iface string) {
	if _, err := exec.LookPath("resolvectl"); err != nil {
		return
	}
	_ = exec.Command("resolvectl", "revert", iface).Run()
}
