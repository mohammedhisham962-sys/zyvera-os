import type { Metadata } from 'next';
import { Inter, Manrope } from 'next/font/google';
import './globals.css';

const inter = Inter({
  subsets: ['latin'],
  variable: '--font-inter',
  display: 'swap',
});

const manrope = Manrope({
  subsets: ['latin'],
  variable: '--font-manrope',
  display: 'swap',
});

export const metadata: Metadata = {
  title: {
    default: 'Zyvera OS — Zyvera Digital',
    template: '%s | Zyvera OS',
  },
  description:
    'AI-powered software development, continuous maintenance, and autonomous engineering governance by Zyvera Digital.',
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${inter.variable} ${manrope.variable}`}>
      <body className="min-h-screen bg-[#FAF9FF] text-[#17152C] antialiased">
        {children}
      </body>
    </html>
  );
}
