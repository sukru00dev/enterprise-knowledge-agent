import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Enterprise Knowledge & Operations",
  description: "Auditable AI Operations Workspace",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="tr">
      <body className="min-h-screen bg-[#FAFAFA] text-[#18181B]">
        {children}
      </body>
    </html>
  );
}
