import type { Metadata } from "next";
import "@fontsource-variable/dm-sans/latin.css";
import "./globals.css";

export const metadata: Metadata = { title: "JobPilot AI | Career workspace", description: "Manage your professional profile, job search, applications, and interview practice." };
export default function RootLayout({children}:{children:React.ReactNode}) {
  return <html lang="en"><body>{children}</body></html>;
}
