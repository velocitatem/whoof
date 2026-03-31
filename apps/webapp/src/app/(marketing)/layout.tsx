import Header from "@/components/Header";
import Footer from "@/components/Footer";

export default function MarketingLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <div className="marketing-bg min-h-screen">
      <Header />
      <main className="min-h-screen">{children}</main>
      <Footer />
    </div>
  );
}
