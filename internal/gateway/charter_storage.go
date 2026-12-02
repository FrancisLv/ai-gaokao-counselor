package gateway

import (
	"context"
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"strings"
)

type CharterObjectStore interface {
	Put(
		context.Context,
		string,
		[]byte,
		string,
	) (string, error)
	Get(context.Context, string) ([]byte, error)
}

type LocalCharterObjectStore struct {
	root string
}

func NewLocalCharterObjectStore(root string) (*LocalCharterObjectStore, error) {
	root = strings.TrimSpace(root)
	if root == "" {
		return nil, fmt.Errorf("CHARTER_STORAGE_DIR_REQUIRED")
	}
	absolute, err := filepath.Abs(root)
	if err != nil {
		return nil, err
	}
	if err := os.MkdirAll(absolute, 0o750); err != nil {
		return nil, err
	}
	return &LocalCharterObjectStore{root: absolute}, nil
}

func (s *LocalCharterObjectStore) Put(
	_ context.Context,
	key string,
	content []byte,
	_ string,
) (string, error) {
	key = filepath.Clean(strings.TrimSpace(key))
	if key == "." || key == "" || filepath.IsAbs(key) ||
		strings.HasPrefix(key, ".."+string(filepath.Separator)) {
		return "", fmt.Errorf("CHARTER_STORAGE_KEY_INVALID")
	}
	path := filepath.Join(s.root, key)
	if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
		return "", err
	}
	if err := os.WriteFile(path, content, 0o640); err != nil {
		return "", err
	}
	return (&url.URL{Scheme: "file", Path: path}).String(), nil
}

func (s *LocalCharterObjectStore) Get(
	_ context.Context,
	uri string,
) ([]byte, error) {
	parsed, err := url.Parse(uri)
	if err != nil || parsed.Scheme != "file" {
		return nil, fmt.Errorf("CHARTER_STORAGE_URI_INVALID")
	}
	path := filepath.Clean(parsed.Path)
	relative, err := filepath.Rel(s.root, path)
	if err != nil || relative == ".." ||
		strings.HasPrefix(relative, ".."+string(filepath.Separator)) {
		return nil, fmt.Errorf("CHARTER_STORAGE_PATH_INVALID")
	}
	return os.ReadFile(path)
}
