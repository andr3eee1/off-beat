import type { Metadata } from "next";
import AccountView from "@/components/account/AccountView";
import SiteHeader from "@/components/SiteHeader";

export const metadata: Metadata = { title: "My account | Off Beat", robots: { index: false } };

export default function Page() {
  return (
    <>
      <SiteHeader page="account" />
      <main className="admin account">
        <AccountView />
      </main>
    </>
  );
}
