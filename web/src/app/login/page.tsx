import type { Metadata } from "next";
import { Suspense } from "react";
import AuthForm from "@/components/account/AuthForm";
import SiteHeader from "@/components/SiteHeader";

export const metadata: Metadata = { title: "Log in | Off Beat" };

export default function Page() {
  return (
    <>
      <SiteHeader page="account" />
      <Suspense>
        <AuthForm mode="login" />
      </Suspense>
    </>
  );
}
