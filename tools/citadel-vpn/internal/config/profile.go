// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

package config

import (
	"crypto/tls"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"regexp"
	"strings"

	"gopkg.in/yaml.v3"
)

// Profile represents the self-contained YAML profile exported by Citadel.
type Profile struct {
	Version   int       `yaml:"version"`
	Project   string    `yaml:"project"`
	Peer      string    `yaml:"peer"`
	Server    ServerCfg `yaml:"server"`
	WireGuard WgCfg     `yaml:"wireguard"`
}

// ServerCfg contains the WebSocket tunnel endpoint and auth metadata.
type ServerCfg struct {
	URL       string `yaml:"url"`
	PeerToken string `yaml:"peer_token"`
	CACertPEM string `yaml:"ca_cert_pem"`
}

// WgCfg contains the client WireGuard interface and routing configuration.
type WgCfg struct {
	PrivateKey          string   `yaml:"private_key"`
	Address             string   `yaml:"address"`
	ServerPublicKey     string   `yaml:"server_public_key"`
	PresharedKey        string   `yaml:"preshared_key"`
	AllowedIPs          []string `yaml:"allowed_ips"`
	DNS                 []string `yaml:"dns"`
	SearchDomains       []string `yaml:"search_domains"`
	PersistentKeepalive int      `yaml:"persistent_keepalive"`
}

// LoadProfile reads and validates a citadel-vpn YAML profile from disk.
func LoadProfile(path string) (*Profile, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("read profile %q: %w", path, err)
	}
	var p Profile
	if err := yaml.Unmarshal(raw, &p); err != nil {
		return nil, fmt.Errorf("parse profile %q: %w", path, err)
	}
	if p.Server.URL == "" {
		return nil, errors.New("profile server.url is required")
	}
	if p.Server.PeerToken == "" {
		return nil, errors.New("profile server.peer_token is required")
	}
	if p.WireGuard.ServerPublicKey == "" {
		return nil, errors.New("profile wireguard.server_public_key is required")
	}
	return &p, nil
}

// BuildTLSConfig constructs a tls.Config trusting the embedded project CA cert when present.
func (p *Profile) BuildTLSConfig(insecureSkipVerify bool) (*tls.Config, error) {
	tlsCfg := &tls.Config{
		MinVersion:         tls.VersionTLS12,
		InsecureSkipVerify: insecureSkipVerify, //nolint:gosec // explicit opt-in flag only
	}
	if p.Server.CACertPEM == "" {
		return tlsCfg, nil
	}
	pool, err := x509.SystemCertPool()
	if err != nil || pool == nil {
		pool = x509.NewCertPool()
	}
	if ok := pool.AppendCertsFromPEM([]byte(p.Server.CACertPEM)); !ok {
		return nil, errors.New("failed to append embedded CA certificate PEM")
	}
	tlsCfg.RootCAs = pool
	return tlsCfg, nil
}

// RenderWGQuickConf renders a wg-quick configuration pointing at localEndpoint.
func (p *Profile) RenderWGQuickConf(localEndpoint string) string {
	var b strings.Builder
	b.WriteString("[Interface]\n")
	if p.WireGuard.PrivateKey != "" {
		fmt.Fprintf(&b, "PrivateKey = %s\n", p.WireGuard.PrivateKey)
	}
	if p.WireGuard.Address != "" {
		fmt.Fprintf(&b, "Address = %s\n", p.WireGuard.Address)
	}
	if len(p.WireGuard.DNS) > 0 {
		fmt.Fprintf(&b, "DNS = %s\n", strings.Join(p.WireGuard.DNS, ", "))
	}
	b.WriteString("\n[Peer]\n")
	fmt.Fprintf(&b, "PublicKey = %s\n", p.WireGuard.ServerPublicKey)
	if p.WireGuard.PresharedKey != "" {
		fmt.Fprintf(&b, "PresharedKey = %s\n", p.WireGuard.PresharedKey)
	}
	fmt.Fprintf(&b, "Endpoint = %s\n", localEndpoint)
	if len(p.WireGuard.AllowedIPs) > 0 {
		fmt.Fprintf(&b, "AllowedIPs = %s\n", strings.Join(p.WireGuard.AllowedIPs, ", "))
	}
	keepalive := p.WireGuard.PersistentKeepalive
	if keepalive <= 0 {
		keepalive = 25
	}
	fmt.Fprintf(&b, "PersistentKeepalive = %d\n", keepalive)
	return b.String()
}

var nonIfaceChars = regexp.MustCompile(`[^a-zA-Z0-9-]+`)

// SanitizeInterfaceName builds a valid Linux WireGuard interface name (<= 15 chars).
func SanitizeInterfaceName(project string) string {
	cleaned := strings.Trim(nonIfaceChars.ReplaceAllString(strings.ToLower(project), "-"), "-")
	if cleaned == "" {
		return "wg-citadel"
	}
	name := "wg-" + cleaned
	if len(name) > 15 {
		name = strings.TrimRight(name[:15], "-")
	}
	return name
}

// Base64KeyToHex converts a base64-encoded 32-byte WireGuard key into hex for UAPI.
func Base64KeyToHex(key string) (string, error) {
	raw, err := base64.StdEncoding.DecodeString(strings.TrimSpace(key))
	if err != nil {
		return "", fmt.Errorf("invalid base64 key: %w", err)
	}
	if len(raw) != 32 {
		return "", fmt.Errorf("expected 32-byte WireGuard key, got %d bytes", len(raw))
	}
	return hex.EncodeToString(raw), nil
}
