import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "SistemAutomata",
  description: "Plataforma operativa de automatización, notificaciones y agentes IA",
  manifest: "/manifest.webmanifest",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="es">
      <body>{children}</body>
    </html>
  );
}
