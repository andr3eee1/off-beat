import Link from "next/link";
import AccountMenu from "./account/AccountMenu";
import ThemeToggle from "./ThemeToggle";

interface Props {
  page: "home" | "studio" | "account";
}

// Nav shared by the landing page, the studio and the account pages.
export default function SiteHeader({ page }: Props) {
  return (
    <header className="site-header">
      <nav className="nav" aria-label="Main">
        <Link href="/" className="logo" aria-label="Off Beat home">
          <span className="logo-mark" aria-hidden="true">
            <i />
            <i />
            <i />
            <i />
          </span>
          Off Beat
        </Link>
        <ul className="nav-links">
          <li>
            <Link href="/#how">How it works</Link>
          </li>
          <li>
            <Link href="/#templates">Templates</Link>
          </li>
          <li>
            <Link href="/#take-home">What you get</Link>
          </li>
        </ul>
        <div className="nav-actions">
          <ThemeToggle />
          <AccountMenu />
          {page !== "studio" ? (
            <Link href="/studio" className="btn btn-primary">
              Make clips
            </Link>
          ) : (
            <Link href="/" className="btn">
              Home
            </Link>
          )}
        </div>
      </nav>
    </header>
  );
}
