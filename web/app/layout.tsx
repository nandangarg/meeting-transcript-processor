import "./globals.css";
import Link from "next/link";

export const metadata = { title: "Meeting Transcripts" };

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header><Link href="/">Meeting Transcripts</Link></header>
        <main>{children}</main>
      </body>
    </html>
  );
}
