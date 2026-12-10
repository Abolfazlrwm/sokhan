"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Archive, AudioLines, LogIn, Plus } from "lucide-react";
import { AccountMenu } from "@/components/account-menu";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { ThemeToggle } from "@/components/theme-toggle";
import { logout } from "@/lib/api";
import { useSession } from "@/lib/session";

export function SiteHeader() {
  const t = useTranslations("nav");
  const locale = useLocale();
  const pathname = usePathname();
  const router = useRouter();
  const { ready, signedIn, email } = useSession();
  const [signingOut, setSigningOut] = useState(false);

  async function handleSignOut() {
    setSigningOut(true);
    await logout();
    setSigningOut(false);
    router.replace("/login");
  }

  const otherLocale = locale === "fa" ? "en" : "fa";

  // Another locale is another root layout (lang, dir, fonts and the
  // pre-paint theme script), so it loads as a fresh document. Swapped on
  // the client, React re-rendered <html> and re-created the theme <script>,
  // which it reports as an error ("Encountered a script tag while rendering
  // React component").
  function switchLanguage() {
    const path = pathname === "/" ? "" : pathname;
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign(`/${otherLocale}${path}${window.location.search}`);
  }

  // A 360-pixel phone has no room for the labels (the English ones made the
  // page 471 px wide): there the links are icons with screen-reader labels,
  // and the logo is the way home.
  const navItems = [
    { href: "/", label: t("home"), icon: null },
    { href: "/new", label: t("new"), icon: Plus },
    { href: "/jobs", label: t("archive"), icon: Archive },
  ];

  return (
    <header className="sticky top-0 z-40 border-b border-stone-200 bg-white/90 backdrop-blur supports-[backdrop-filter]:bg-white/75">
      <div className="mx-auto flex h-16 w-full max-w-5xl items-center justify-between gap-4 px-4 sm:px-6">
        <Link
          href="/"
          className="flex items-center gap-2.5 rounded-lg focus-visible:ring-2 focus-visible:ring-teal-700 focus-visible:ring-offset-2"
        >
          <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-teal-700 text-white">
            <AudioLines className="h-5 w-5" aria-hidden="true" />
          </span>
          <span className="leading-tight">
            <span className="block text-lg font-bold text-stone-900">{t("brand")}</span>
            <span className="hidden text-xs text-stone-500 sm:block">{t("brandTagline")}</span>
          </span>
        </Link>

        <nav aria-label={t("navLabel")} className="flex items-center gap-1 sm:gap-2">
          {navItems.map((item) => {
            const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`${Icon ? "inline-flex" : "hidden sm:inline-flex"} items-center whitespace-nowrap rounded-lg px-2 py-2 text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:ring-teal-700 sm:px-3 ${
                  active
                    ? "bg-teal-50 text-teal-800"
                    : "text-stone-600 hover:bg-stone-100 hover:text-stone-900"
                }`}
              >
                {Icon && <Icon className="h-4 w-4 sm:hidden" aria-hidden="true" />}
                <span className={Icon ? "hidden sm:inline" : undefined}>{item.label}</span>
                {Icon && <span className="sr-only sm:hidden">{item.label}</span>}
              </Link>
            );
          })}
          <button
            type="button"
            onClick={switchLanguage}
            aria-label={otherLocale === "en" ? t("switchToEn") : t("switchToFa")}
            className="rounded-lg border border-stone-300 px-3 py-2 text-sm font-medium text-stone-700 transition-colors hover:border-teal-700 hover:text-teal-800 focus-visible:ring-2 focus-visible:ring-teal-700"
          >
            {otherLocale === "en" ? "EN" : "فا"}
          </button>
          <ThemeToggle />
          {ready && signedIn && (
            <AccountMenu email={email} signingOut={signingOut} onSignOut={handleSignOut} />
          )}
          {ready && !signedIn && pathname !== "/login" && (
            <Link
              href="/login"
              className="inline-flex items-center gap-1.5 rounded-lg bg-teal-700 px-3 py-2 text-sm font-medium text-white transition-colors hover:bg-teal-600 focus-visible:ring-2 focus-visible:ring-teal-700 focus-visible:ring-offset-2"
            >
              <LogIn className="h-4 w-4 rtl:-scale-x-100" aria-hidden="true" />
              <span className="hidden sm:inline">{t("signIn")}</span>
              <span className="sr-only sm:hidden">{t("signIn")}</span>
            </Link>
          )}
        </nav>
      </div>
    </header>
  );
}
