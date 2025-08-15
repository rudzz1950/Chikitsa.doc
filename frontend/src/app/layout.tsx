import type { Metadata, Viewport } from "next";
import { AppShell } from "@/components/AppShell";
import { AppStateProvider } from "@/lib/store";
import "./globals.css";

export const metadata: Metadata = {
  title: "MedAI Contextual Memory — Patient & Clinician Portal",
  description: "Patient-owned HL7 FHIR R4 medical memory, mobile prescription capture, ABDM import, and cited clinical briefs.",
  manifest: "/manifest.json",
  appleWebApp: {
    capable: true,
    statusBarStyle: "default",
    title: "MedAI Memory",
  },
};

export const viewport: Viewport = {
  themeColor: "#0d9488",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <AppStateProvider>
          <AppShell>{children}</AppShell>
        </AppStateProvider>
      </body>
    </html>
  );
}
