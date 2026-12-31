// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

package client

import "testing"

func TestParsePortForward(t *testing.T) {
	fwd, err := ParsePortForward("5432:pg-rw.myproject2.svc.cluster.local:5432")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if fwd.LocalAddr != "127.0.0.1:5432" {
		t.Fatalf("unexpected LocalAddr: %q", fwd.LocalAddr)
	}
	if fwd.RemoteAddr != "pg-rw.myproject2.svc.cluster.local:5432" {
		t.Fatalf("unexpected RemoteAddr: %q", fwd.RemoteAddr)
	}

	for _, bad := range []string{"", "5432:host", "abc:host:5432", "5432::5432", "5432:host:99999"} {
		if _, err := ParsePortForward(bad); err == nil {
			t.Fatalf("expected error for invalid forward %q", bad)
		}
	}
}
