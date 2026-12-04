"use client";

import { useState, useEffect, useCallback } from "react";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import type { NotificationRead } from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import { usePushNotifications } from "@/hooks/usePushNotifications";
import { useRealtimeEvents } from "@/hooks/useRealtimeEvents";
import { Bell, BellRing, Check, RefreshCw, Mail, Phone, Share2, type LucideIcon } from "lucide-react";

const CHANNEL_ICON: Record<string, LucideIcon> = {
  in_app: Bell,
  email: Mail,
  slack: Share2,
  push: Phone,
};

const cardClass = (n: NotificationRead) =>
  n.read_at ? "p-3 bg-zinc-900/30" : "p-3 border-l-2 border-l-accent";

function NotificationItem({
  n,
  onMarkRead,
}: {
  n: NotificationRead;
  onMarkRead: (id: string) => void;
}) {
  const IconComponent = CHANNEL_ICON[n.channel] || Bell;
  return (
    <Card className={cardClass(n)}>
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <IconComponent className="h-4 w-4 text-zinc-500" />
          <span className="text-xs font-medium text-zinc-300 uppercase tracking-wider">
            {n.category}
          </span>
        </div>
        <span className="text-xs text-zinc-500">
          {new Date(n.created_at).toLocaleString()}
        </span>
      </div>
      <h3 className="font-medium text-zinc-200 mt-1 mb-1">{n.title}</h3>
      {n.body && <p className="text-sm text-zinc-400">{n.body}</p>}
      <div className="mt-2 flex items-center gap-2">
        <span className="text-[10px] px-1.5 py-0.5 rounded bg-zinc-800 text-zinc-500 border border-zinc-700">
          {n.channel}
        </span>
        {!n.read_at && (
          <button
            onClick={() => onMarkRead(n.id)}
            className="inline-flex items-center text-xs text-blue-400 hover:underline ml-auto"
          >
            <Check className="h-3 w-3 mr-1" /> Marcar leída
          </button>
        )}
      </div>
    </Card>
  );
}

export default function NotificationsPage() {
  const { currentOrganization } = useAuth();
  const push = usePushNotifications();
  const [items, setItems] = useState<NotificationRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [unread, setUnread] = useState(0);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await api.listNotifications({ limit: "100" });
      setItems(data.items || []);
      setUnread(data.unread || 0);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cargando notificaciones");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, currentOrganization?.id]);

  useRealtimeEvents((event) => {
    if (event.type.startsWith("notification.")) {
      load();
    }
  });

  const handleMarkRead = (id: string) => {
    api
      .markNotificationsRead([id])
      .then(() => load())
      .catch((e: unknown) =>
        setError(e instanceof Error ? e.message : "Error marcando como leídas"),
      );
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Notificaciones</h1>
          <p className="text-zinc-400 text-sm">Bandeja multicanal (in-app, email, Slack, push)</p>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs px-2 py-1 rounded bg-zinc-800 text-zinc-400 border border-zinc-700">
            {unread} no leídas
          </span>
          {push.supported && (
            <button
              onClick={push.enabled ? push.unsubscribe : push.register}
              className="flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm hover:bg-surface-overlay"
            >
              <BellRing className="h-4 w-4 text-accent" />
              {push.enabled ? "Desactivar Push" : "Activar Push"}
            </button>
          )}
          <button
            onClick={load}
            className="flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm hover:bg-surface-overlay"
          >
            <RefreshCw className="h-4 w-4" /> Actualizar
          </button>
        </div>
      </div>

      {(error || push.error) && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200">
          {error || push.error}
        </div>
      )}

      <div className="space-y-2">
        {loading ? (
          <div className="p-4 text-center text-zinc-500">Cargando…</div>
        ) : items.length === 0 ? (
          <div className="p-8 text-center text-zinc-500">Sin notificaciones.</div>
        ) : (
          items.map((n) => <NotificationItem key={n.id} n={n} onMarkRead={handleMarkRead} />)
        )}
      </div>

      {unread > 0 && (
        <div className="mt-6 flex gap-2">
          <button
            onClick={() => {
              api
                .markNotificationsRead(items.filter((n) => !n.read_at).map((n) => n.id))
                .then(() => load())
                .catch((e: unknown) =>
                  setError(e instanceof Error ? e.message : "Error marcando como leídas"),
                );
            }}
            className="flex items-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-hover"
          >
            <Check className="h-4 w-4" /> Marcar todo leído
          </button>
        </div>
      )}
    </div>
  );
}
