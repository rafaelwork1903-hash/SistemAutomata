import { NextRequest, NextResponse } from "next/server";
import {
  authenticateBearer,
  dispatchApiRequest,
  getMockBackendStore,
  type RealtimeListener,
} from "@/lib/mock-backend";

export const dynamic = "force-dynamic";

function isMockBackendEnabled(): boolean {
  return Boolean(process.env.CONTROL_PLANE_API_DIR) || process.env.ENABLE_MOCK_BACKEND === "true";
}

function collectHeaders(req: NextRequest): Record<string, string | undefined> {
  const out: Record<string, string | undefined> = {};
  req.headers.forEach((value, key) => {
    out[key.toLowerCase()] = value;
  });
  return out;
}

function handleEventsStream(req: NextRequest): Response {
  const store = getMockBackendStore();
  const session = authenticateBearer(store, req.headers.get("authorization") ?? undefined);
  if (!session) {
    return NextResponse.json({ detail: "No autenticado" }, { status: 401 });
  }

  const encoder = new TextEncoder();
  let cleanup: (() => void) | null = null;

  const stream = new ReadableStream({
    start(controller) {
      const safeEnqueue = (chunk: string) => {
        try {
          controller.enqueue(encoder.encode(chunk));
        } catch {
          // Stream already closed
        }
      };

      safeEnqueue(": connected\n\n");

      const listener: RealtimeListener = (event) => {
        if (event.orgId !== session.orgId) return;
        safeEnqueue(`data: ${JSON.stringify({ type: event.type, payload: event.payload })}\n\n`);
      };

      store.listeners.add(listener);
      const heartbeat = setInterval(() => safeEnqueue(": ping\n\n"), 25_000);

      cleanup = () => {
        clearInterval(heartbeat);
        store.listeners.delete(listener);
      };

      req.signal.addEventListener("abort", () => {
        cleanup?.();
        try {
          controller.close();
        } catch {
          // Ignore close errors
        }
      });
    },
    cancel() {
      cleanup?.();
    },
  });

  return new Response(stream, {
    status: 200,
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
    },
  });
}

async function handleRequest(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<Response> {
  if (!isMockBackendEnabled()) {
    return NextResponse.json(
      { detail: "Mock backend disabled; configure NEXT_PUBLIC_API_URL to target FastAPI." },
      { status: 404 },
    );
  }
  const { path } = await context.params;
  if (req.method === "GET" && path.length === 1 && path[0] === "events") {
    return handleEventsStream(req);
  }

  let body: unknown = undefined;
  if (req.method !== "GET" && req.method !== "HEAD" && req.method !== "DELETE") {
    const text = await req.text();
    if (text.trim()) {
      try {
        body = JSON.parse(text);
      } catch {
        return NextResponse.json({ detail: "JSON inválido en el cuerpo de la petición." }, { status: 400 });
      }
    }
  }

  const result = dispatchApiRequest(getMockBackendStore(), {
    method: req.method,
    pathSegments: path,
    query: req.nextUrl.searchParams,
    headers: collectHeaders(req),
    body,
  });

  if (result.status === 204) {
    return new Response(null, { status: 204 });
  }
  if (typeof result.rawBody === "string") {
    return new Response(result.rawBody, {
      status: result.status,
      headers: result.headers ?? { "Content-Type": "text/plain; charset=utf-8" },
    });
  }
  return NextResponse.json(result.body ?? null, {
    status: result.status,
    ...(result.headers ? { headers: result.headers } : {}),
  });
}

export async function GET(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return handleRequest(req, ctx);
}

export async function POST(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return handleRequest(req, ctx);
}

export async function PUT(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return handleRequest(req, ctx);
}

export async function PATCH(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return handleRequest(req, ctx);
}

export async function DELETE(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return handleRequest(req, ctx);
}
