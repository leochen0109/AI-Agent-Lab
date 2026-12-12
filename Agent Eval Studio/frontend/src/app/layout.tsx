import "./globals.css";
import type { Metadata } from "next";
import { Shell } from "@/components/Shell";

export const metadata: Metadata = {
  title: "Agent Eval Studio · LLM Data Processing Solution",
  description: "Agent evaluation & continuous improvement platform. First scenario: Video Agent.",
};

// set theme before paint to avoid a flash
const themeScript = `try{var t=localStorage.getItem('ldps-theme-v62')||'light';document.documentElement.dataset.theme=t}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body>
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
