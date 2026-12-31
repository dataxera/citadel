// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

package wsproto

import (
	"testing"
	"time"
)

func TestValidatePeerToken(t *testing.T) {
	now := time.Now().UTC()
	activeTok := "cvpn_active"
	expiredTok := "cvpn_expired"
	tokens := map[string]PeerTokenMeta{
		HashToken(activeTok): {
			PeerName:   "dev-laptop",
			AssignedIP: "10.250.1.2",
			ExpiresAt:  now.Add(24 * time.Hour).Format(time.RFC3339),
		},
		HashToken(expiredTok): {
			PeerName:   "old-laptop",
			AssignedIP: "10.250.1.3",
			ExpiresAt:  now.Add(-5 * time.Minute).Format(time.RFC3339),
		},
	}

	if _, meta, ok := ValidatePeerToken(activeTok, tokens, now); !ok || meta.PeerName != "dev-laptop" {
		t.Fatalf("expected active token to validate, got ok=%v meta=%+v", ok, meta)
	}
	if _, _, ok := ValidatePeerToken(expiredTok, tokens, now); ok {
		t.Fatalf("expected expired token to be rejected")
	}
	if _, _, ok := ValidatePeerToken("cvpn_unknown", tokens, now); ok {
		t.Fatalf("expected unknown token to be rejected")
	}
}

func TestExtractBearerToken(t *testing.T) {
	if got := ExtractBearerToken("Bearer cvpn_123"); got != "cvpn_123" {
		t.Fatalf("unexpected token: %q", got)
	}
	if got := ExtractBearerToken("Basic abc"); got != "" {
		t.Fatalf("expected empty token for Basic header, got %q", got)
	}
}
