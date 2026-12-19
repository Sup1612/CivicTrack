import "./globals.css";
export const metadata = { title: "CivicTrack", description: "Verified infrastructure intelligence for rural India" };
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (<html lang="en"><body>{children}</body></html>);
}
