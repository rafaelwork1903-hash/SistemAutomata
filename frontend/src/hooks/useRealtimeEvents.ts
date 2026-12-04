"use client";

import { useEffect, useRef, useState } from "react";
import { API_BASE } from "@/lib/api-client";
import { useAuth } from "@/contexts/AuthContext";

export interface RealtimeEvent {
  type: string;
  payload: Record<string, unknown>;
}

/**
 * SSE hook for real-time tasks, agent steps, approvals, and notifications.
 * Uses fetch + ReadableStream because native EventSource cannot send
 * Authorization: Bearer headers.
 */
export function useRealtimeEvents(
  onEvent?: (event: RealtimeEvent) => void,
  enabled = true,
) {
  const { tokens, currentOrganization } = useAuth();
  const [connected, setConnected] = useState(false);
  const [lastEvent, setLastEvent] = useState<RealtimeEvent | null>(null);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  useEffect(() => {
    const token = tokens.accessToken;
    if (!enabled || !token || !currentOrganization) {
      setConnected(false);
      return;
    }

    let cancelled = false;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let controller = new AbortController();
    let backoffMs = 1500;

    async function connect() {
      if (cancelled) return;
      controller = new AbortController();
      try {
        const res = await fetch(`${API_BASE}/api/v1/events`, {
          method: "GET",
          headers: {
            Accept: "text/event-stream",
            Authorization: `Bearer ${token}`,
          },
          signal: controller.signal,
        });

        if (!res.ok || !res.body) {
          throw new Error(`SSE HTTP ${res.status}`);
        }

        setConnected(true);
        backoffMs = 1500;

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (!cancelled) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          const chunks = buffer.split("\n\n");
          buffer = chunks.pop() ?? "";

          for (const chunk of chunks) {
            for (const line of chunk.split("\n")) {
              if (!line.startsWith("data:")) continue;
              const raw = line.slice(5).trim();
              if (!raw) continue;
              try {
                const parsed = JSON.parse(raw) as RealtimeEvent;
                setLastEvent(parsed);
                onEventRef.current?.(parsed);
              } catch {
                // Ignore malformed SSE frames
              }
            }
          }
        }
      } catch {
        if (cancelled) return;
      } finally {
        if (!cancelled) {
          setConnected(false);
          reconnectTimer = setTimeout(connect, backoffMs);
          backoffMs = Math.min(backoffMs * 2, 30000);
        }
      }
    }

    connect();

    return () => {
      cancelled = true;
      controller.abort();
      if (reconnectTimer) clearTimeout(reconnectTimer);
      setConnected(false);
    };
  }, [tokens.accessToken, currentOrganization, enabled]);

  return { connected, lastEvent };
}
