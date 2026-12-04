"use client";

import { useEffect, useState, useCallback } from "react";
import { api } from "@/lib/api-client";
import { useAuth } from "@/contexts/AuthContext";

// Web Push (VAPID) registration hook for mobile PWA notifications.
// Registers /sw.js passively, checks existing subscription without prompting,
// and exposes `register()` for explicit user-initiated opt-in.

export function usePushNotifications() {
  const { user } = useAuth();
  const [subscription, setSubscription] = useState<PushSubscription | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [supported, setSupported] = useState(false);

  const syncSubscription = useCallback(async (sub: PushSubscription) => {
    const p256dh = sub.getKey("p256dh");
    const auth = sub.getKey("auth");
    if (!p256dh || !auth) {
      throw new Error("La suscripción Web Push no contiene claves válidas");
    }
    await api.subscribePush({
      endpoint: sub.endpoint,
      keys: {
        p256dh: arrayBufferToBase64(p256dh),
        auth: arrayBufferToBase64(auth),
      },
      user_agent: navigator.userAgent,
    });
  }, []);

  useEffect(() => {
    const isSupported =
      typeof window !== "undefined" &&
      "serviceWorker" in navigator &&
      "PushManager" in window;
    setSupported(isSupported);
    if (!isSupported) return;

    let active = true;
    navigator.serviceWorker
      .register("/sw.js")
      .then(() => navigator.serviceWorker.ready)
      .then((reg) => reg.pushManager.getSubscription())
      .then(async (existing) => {
        if (!active || !existing) return;
        setSubscription(existing);
        setEnabled(true);
        if (user) {
          await syncSubscription(existing).catch(() => {
            // Silent background sync failure; user can re-register manually
          });
        }
      })
      .catch(() => {
        // Service worker registration may fail on insecure origins
      });

    return () => {
      active = false;
    };
  }, [user, syncSubscription]);

  const register = useCallback(async () => {
    setError(null);
    if (
      typeof window === "undefined" ||
      !("serviceWorker" in navigator) ||
      !("PushManager" in window)
    ) {
      setSupported(false);
      setError("Este navegador no soporta Web Push");
      return;
    }
    setSupported(true);

    const vapidKey = process.env.NEXT_PUBLIC_VAPID_PUBLIC_KEY ?? "";
    if (!vapidKey) {
      setError("Falta configurar NEXT_PUBLIC_VAPID_PUBLIC_KEY en el entorno");
      return;
    }

    try {
      await navigator.serviceWorker.register("/sw.js");
      const registration = await navigator.serviceWorker.ready;
      const existing = await registration.pushManager.getSubscription();

      if (existing) {
        setSubscription(existing);
        setEnabled(true);
        await syncSubscription(existing);
        return;
      }

      const permission = await Notification.requestPermission();
      if (permission !== "granted") {
        setError("Permiso de notificaciones denegado");
        return;
      }

      const newSub = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(vapidKey) as unknown as BufferSource,
      });

      setSubscription(newSub);
      setEnabled(true);
      await syncSubscription(newSub);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : "Error registrando Web Push";
      setError(msg);
    }
  }, [syncSubscription]);

  const unsubscribe = useCallback(async () => {
    if (!subscription) return;
    setError(null);
    try {
      await subscription.unsubscribe();
      setSubscription(null);
      setEnabled(false);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : "Error desuscribiendo";
      setError(msg);
    }
  }, [subscription]);

  return {
    supported,
    enabled,
    subscription,
    error,
    register,
    unsubscribe,
  };
}

function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary);
}

function urlBase64ToUint8Array(base64String: string): Uint8Array {
  if (!base64String) return new Uint8Array(0);
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  return new Uint8Array([...rawData].map((c) => c.charCodeAt(0)));
}
