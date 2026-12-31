// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

package config

import (
	"encoding/base64"
	"strings"
	"testing"
)

func TestRenderWGQuickConf(t *testing.T) {
	p := &Profile{
		Version: 1,
		Project: "myproject2",
		Peer:    "laptop",
		WireGuard: WgCfg{
			PrivateKey:          "privkey",
			Address:             "10.250.1.2/32",
			ServerPublicKey:     "serverpub",
			PresharedKey:        "pskval",
			AllowedIPs:          []string{"10.96.0.0/12", "10.244.0.0/16"},
			DNS:                 []string{"10.96.0.10"},
			PersistentKeepalive: 25,
		},
	}

	conf := p.RenderWGQuickConf("127.0.0.1:41234")
	for _, want := range []string{
		"PrivateKey = privkey",
		"Address = 10.250.1.2/32",
		"DNS = 10.96.0.10",
		"PublicKey = serverpub",
		"PresharedKey = pskval",
		"Endpoint = 127.0.0.1:41234",
		"AllowedIPs = 10.96.0.0/12, 10.244.0.0/16",
		"PersistentKeepalive = 25",
	} {
		if !strings.Contains(conf, want) {
			t.Fatalf("expected %q in rendered wg-quick conf:\n%s", want, conf)
		}
	}
}

func TestSanitizeInterfaceName(t *testing.T) {
	if got := SanitizeInterfaceName("myproject2"); got != "wg-myproject2" {
		t.Fatalf("unexpected interface name: %q", got)
	}
	long := SanitizeInterfaceName("very-long-project-name-exceeding-limit")
	if len(long) > 15 {
		t.Fatalf("interface name exceeds 15 chars: %q (%d)", long, len(long))
	}
	if got := SanitizeInterfaceName("!!!"); got != "wg-citadel" {
		t.Fatalf("expected fallback wg-citadel, got %q", got)
	}
}

func TestBase64KeyToHex(t *testing.T) {
	raw := make([]byte, 32)
	for i := range raw {
		raw[i] = byte(i)
	}
	b64 := base64.StdEncoding.EncodeToString(raw)
	hexKey, err := Base64KeyToHex(b64)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(hexKey) != 64 {
		t.Fatalf("expected 64 hex chars, got %d", len(hexKey))
	}
	if _, err := Base64KeyToHex(base64.StdEncoding.EncodeToString([]byte("short"))); err == nil {
		t.Fatalf("expected error for short key")
	}
}
