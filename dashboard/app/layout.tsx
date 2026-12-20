import type { Metadata } from 'next';
import { Geist, Geist_Mono } from 'next/font/google';
import './globals.css';

const geistSans = Geist({
  variable: '--font-geist-sans',
  subsets: ['latin'],
});

const geistMono = Geist_Mono({
  variable: '--font-geist-mono',
  subsets: ['latin'],
});

export const metadata: Metadata = {
  metadataBase: new URL('http://localhost:3000'),
  title: 'MOSAIC — Research Operating System',
  description: 'An evidence-linked equity research and trade decision dashboard.',
  openGraph: {
    title: 'MOSAIC',
    description: 'Evidence-linked equity research',
    type: 'website',
    images: [
      {
        url: '/og.png',
        width: 1200,
        height: 630,
        alt: 'MOSAIC — Evidence-linked equity research',
      },
    ],
  },
  twitter: {
    card: 'summary_large_image',
    title: 'MOSAIC',
    description: 'Evidence-linked equity research',
    images: ['/og.png'],
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body
        className={`${geistSans.variable} ${geistMono.variable} antialiased`}
      >
        {children}
      </body>
    </html>
  );
}
