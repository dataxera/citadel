// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

package wsproto

import (
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"strings"
	"time"
)

// PeerTokenMeta stores authorization metadata for one active peer token hash.
type PeerTokenMeta struct {
	PeerName   string `json:"peer_name"`
	AssignedIP string `json:"assigned_ip"`
	ExpiresAt  string `json:"expires_at,omitempty"`
}

// HashToken returns the lowercase SHA-256 hex digest of a raw bearer token.
func HashToken(token string) string {
	sum := sha256.Sum256([]byte(token))
	return hex.EncodeToString(sum[:])
}

// ExtractBearerToken parses an Authorization header of form "Bearer <token>".
func ExtractBearerToken(authHeader string) string {
	parts := strings.SplitN(strings.TrimSpace(authHeader), " ", 2)
	if len(parts) != 2 || !strings.EqualFold(parts[0], "Bearer") {
		return ""
	}
	return strings.TrimSpace(parts[1])
}

// ValidatePeerToken performs a constant-time hash lookup and expiry check.
func ValidatePeerToken(rawToken string, tokens map[string]PeerTokenMeta, now time.Time) (string, PeerTokenMeta, bool) {
	if rawToken == "" || len(tokens) == 0 {
		return "", PeerTokenMeta{}, false
	}
	candidate := []byte(HashToken(rawToken))
	for hashHex, meta := range tokens {
		if subtle.ConstantTimeCompare(candidate, []byte(hashHex)) == 1 {
			if meta.ExpiresAt != "" {
				exp, err := time.Parse(time.RFC3339, meta.ExpiresAt)
				if err != nil || !exp.After(now) {
					return "", PeerTokenMeta{}, false
				}
			}
			return hashHex, meta, true
		}
	}
	return "", PeerTokenMeta{}, false
}
