import { lazy, Suspense, useEffect } from "react";
import { navigate, usePathname } from "@/lib/router";
import { useSession, useSessionChecked } from "@/lib/session";
import LoginPage from "@/pages/Login";
import OnboardingPage from "@/pages/Onboarding";
import StudioPage from "@/pages/Studio";
import { useUseCase } from "@/lib/spec";

/** The reference page loads only when it's opened */
const ComponentsPage = lazy(() => import("@/pages/Components"));

export default function App() {
  const path = usePathname().replace(/\/+$/, "") || "/";
  const session = useSession();
  // Wait for the server's sign-in check, so the email sign-in never flashes up when
  // Entra ID has already signed the user in.
  const checked = useSessionChecked();
  const { spec } = useUseCase();
  // Every workflow is created through onboarding and edited in the Studio.
  // /login is only for signing in
  const to = !checked
    ? null
    : !session && path !== "/login" && path !== "/components"
      ? "/login"
      : session && path === "/login"
        ? "/"
        : session && path !== "/new" && path !== "/components" && !spec ? "/new" : session && path === "/syndicate" ? "/" : null;
  useEffect(() => {
    if (to) navigate(to, { replace: true });
  }, [to]);


  if (path === "/components")
    return (
      <Suspense fallback={null}>
        <ComponentsPage />
      </Suspense>
    );
  if (!checked) return null;
  if (!session) return <LoginPage />;
  if (path === "/login" || to) return null;
  return path === "/new" ? <OnboardingPage /> : <StudioPage />;
}

