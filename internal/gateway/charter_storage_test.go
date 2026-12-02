package gateway

import (
	"context"
	"testing"
)

func TestLocalCharterObjectStoreIsContentAddressable(t *testing.T) {
	store, err := NewLocalCharterObjectStore(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	uri, err := store.Put(
		context.Background(),
		"charters/aa/abc.txt",
		[]byte("charter"),
		"text/plain",
	)
	if err != nil {
		t.Fatal(err)
	}
	content, err := store.Get(context.Background(), uri)
	if err != nil {
		t.Fatal(err)
	}
	if string(content) != "charter" {
		t.Fatalf("content = %q", content)
	}
}
