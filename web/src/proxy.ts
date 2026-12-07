import createMiddleware from "next-intl/middleware";
import { routing } from "./i18n/routing";

// Next.js 16 renamed the `middleware` file convention to `proxy`; it runs
// before every page request and adds the locale prefix (fa/en).
export default createMiddleware(routing);

export const config = {
  // /api is the proxied backend: it must not get a locale prefix.
  matcher: ["/((?!api/|_next/static|_next/image|favicon.ico|.*\\..*).*)"],
};
