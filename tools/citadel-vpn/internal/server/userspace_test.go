// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

package server

import (
	"encoding/base64"
	"os"
	"strings"
	"testing"
	"time"
)

func TestForwarderTUNReadBlocksUntilClose(t *testing.T) {
	ftun, err := newForwarderTUN(userspaceMTU)
	if err != nil {
		t.Fatalf("newForwarderTUN failed: %v", err)
	}

	errCh := make(chan error, 1)
	go func() {
		bufs := [][]byte{make([]byte, 2048)}
		sizes := make([]int, 1)
		_, rerr := ftun.Read(bufs, sizes, 0)
		errCh <- rerr
	}()

	select {
	case rerr := <-errCh:
		t.Fatalf("expected Read to block when queue is empty, returned early: %v", rerr)
	case <-time.After(100 * time.Millisecond):
	}

	_ = ftun.Close()
	select {
	case rerr := <-errCh:
		if rerr != os.ErrClosed {
			t.Fatalf("expected os.ErrClosed after Close, got %v", rerr)
		}
	case <-time.After(1 * time.Second):
		t.Fatalf("expected Read to unblock after Close")
	}
}

func TestWgConfToUAPI(t *testing.T) {
	key := func(b byte) string {
		buf := make([]byte, 32)
		for i := range buf {
			buf[i] = b
		}
		return base64.StdEncoding.EncodeToString(buf)
	}

	conf := `
[Interface]
Address = 10.250.1.1/24
ListenPort = 51820
PrivateKey = ` + key(1) + `

# peer: laptop
[Peer]
PublicKey = ` + key(2) + `
PresharedKey = ` + key(3) + `
AllowedIPs = 10.250.1.2/32
`
	uapi, err := wgConfToUAPI(conf)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	for _, want := range []string{
		"private_key=" + strings.Repeat("01", 32),
		"listen_port=51820",
		"replace_peers=true",
		"public_key=" + strings.Repeat("02", 32),
		"preshared_key=" + strings.Repeat("03", 32),
		"allowed_ip=10.250.1.2/32",
	} {
		if !strings.Contains(uapi, want) {
			t.Fatalf("expected %q in UAPI:\n%s", want, uapi)
		}
	}
}
