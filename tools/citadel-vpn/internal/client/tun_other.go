// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

//go:build !linux && !darwin && !windows

package client

import "fmt"

func configureTunInterface(iface, address string, _ []string, _, _ []string, _ int) error {
	return fmt.Errorf("automatic TUN address/route setup for %s (%s) is not implemented on this OS; use 'citadel-vpn proxy'", iface, address)
}

func revertSplitDNS(_ string) {}
