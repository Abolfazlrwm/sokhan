import type { Metadata, Viewport } from "next";
import { notFound } from "next/navigation";
import { hasLocale, NextIntlClientProvider } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import localFont from "next/font/local";
import Script from "next/script";
import { routing } from "@/i18n/routing";
import { SiteHeader } from "@/components/site-header";
import { themeInitScript } from "@/lib/theme";
import "../globals.css";

// Fonts are self-hosted (see src/fonts/README.txt): builds must never depend
// on fetching from Google Fonts at build time — CI runners and air-gapped
// self-hosting both break otherwise.
const vazirmatn = localFont({
  src: [
    { path: "../../fonts/Vazirmatn-Regular.woff2", weight: "400", style: "normal" },
    { path: "../../fonts/Vazirmatn-Medium.woff2", weight: "500", style: "normal" },
    { path: "../../fonts/Vazirmatn-Bold.woff2", weight: "700", style: "normal" },
  ],
  variable: "--font-vazirmatn",
  display: "swap",
});

const inter = localFont({
  src: "../../fonts/InterVariable.woff2",
  weight: "100 900",
  variable: "--font-inter",
  display: "swap",
});

export function generateStaticParams() {
  return routing.locales.map((locale) => ({ locale }));
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "common" });

  return {
    title: t("metaTitle"),
    description: t("metaDescription"),
    icons: { icon: "/favicon.svg" },
  };
}

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#0f766e" },
    { media: "(prefers-color-scheme: dark)", color: "#134e4a" },
  ],
};

export default async function LocaleLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  setRequestLocale(locale);

  const t = await getTranslations("common");

  return (
    <html lang={locale} dir={locale === "fa" ? "rtl" : "ltr"} suppressHydrationWarning>
      <head>
        {/* Applies the saved theme before first paint. next/script keeps it
            out of the React tree on the client: a raw <script> element was
            re-rendered on client navigation, which React warns about. */}
        <Script id="theme-init" strategy="beforeInteractive">
          {themeInitScript}
        </Script>
      </head>
      <body
        className={`${vazirmatn.variable} ${inter.variable} flex min-h-screen flex-col bg-stone-50 text-stone-900 antialiased`}
      >
        <NextIntlClientProvider>
          <SiteHeader />
          <main className="flex-1">{children}</main>
          <footer
            className="mt-auto border-t border-stone-200 bg-white"
            style={{ paddingBottom: "max(1rem, env(safe-area-inset-bottom))" }}
          >
            <div className="mx-auto flex w-full max-w-5xl flex-col items-center justify-between gap-2 px-4 py-6 text-sm text-stone-500 sm:flex-row sm:px-6">
              <p>
                <span className="font-bold text-stone-700">{t("appName")}</span>
                <span aria-hidden="true"> — </span>
                {t("tagline")}
              </p>
              <p>© {new Date().getFullYear()} {t("appName")}</p>
            </div>
          </footer>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
