package main

import (
	"fmt"
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"strings"
	"sync"
	"time"
)

const (
	listenAddr   = ":8080"
	backendURL   = "http://127.0.0.1:5000"
	tokenQuota   = 40000
	quotaWindow  = time.Minute
	bytesPerTok  = 4
)

type quotaEntry struct {
	tokens   int
	resetsAt time.Time
}

type tokenMeter struct {
	mu      sync.Mutex
	clients map[string]*quotaEntry
}

func newTokenMeter() *tokenMeter {
	return &tokenMeter{clients: make(map[string]*quotaEntry)}
}

// charge adds the estimated token cost of a request to the client budget and
// reports how many tokens are still available in the current window.
func (m *tokenMeter) charge(client string, bodyLen int) (remaining int, ok bool) {
	m.mu.Lock()
	defer m.mu.Unlock()

	now := time.Now()
	e := m.clients[client]
	if e == nil || now.After(e.resetsAt) {
		e = &quotaEntry{resetsAt: now.Add(quotaWindow)}
		m.clients[client] = e
	}

	e.tokens += bodyLen / bytesPerTok
	remaining = tokenQuota - e.tokens
	if remaining < 0 {
		remaining = 0
	}
	return remaining, e.tokens <= tokenQuota
}

func clientKey(r *http.Request) string {
	if host, _, found := strings.Cut(r.RemoteAddr, ":"); found {
		return host
	}
	return r.RemoteAddr
}

func main() {
	target, err := url.Parse(backendURL)
	if err != nil {
		log.Fatalf("gateway: bad backend url: %v", err)
	}

	meter := newTokenMeter()
	proxy := httputil.NewSingleHostReverseProxy(target)
	proxy.ModifyResponse = func(res *http.Response) error {
		log.Printf("gateway method=%q path=%q status=%d", res.Request.Method, res.Request.URL.Path, res.StatusCode)
		return nil
	}
	proxy.ErrorHandler = func(w http.ResponseWriter, r *http.Request, err error) {
		log.Printf("gateway proxy error: %v", err)
		log.Printf("gateway method=%q path=%q status=%d", r.Method, r.URL.Path, http.StatusBadGateway)
		w.WriteHeader(http.StatusBadGateway)
	}

	handler := func(w http.ResponseWriter, r *http.Request) {
		remaining, ok := meter.charge(clientKey(r), int(r.ContentLength))
		w.Header().Set("X-RateLimit-Remaining-Tokens", fmt.Sprintf("%d", remaining))
		if !ok {
			log.Printf("gateway method=%q path=%q status=%d", r.Method, r.URL.Path, http.StatusTooManyRequests)
			http.Error(w, "token quota exceeded", http.StatusTooManyRequests)
			return
		}
		proxy.ServeHTTP(w, r)
	}

	log.Printf("Model Chat Gateway listening on %s -> %s", listenAddr, backendURL)
	if err := http.ListenAndServe(listenAddr, http.HandlerFunc(handler)); err != nil {
		log.Fatalf("gateway: %v", err)
	}
}
