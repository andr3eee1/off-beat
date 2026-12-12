import Link from "next/link";

interface Props {
  page: "home" | "studio";
}

// Yellow event strip and the nav shared by the landing page and the studio.
export default function SiteHeader({ page }: Props) {
  return (
    <header className="site-header">
      <p className="strip">Built at HACKSTAGE / 12–13 December 2026 / Bucharest</p>
      <nav className="nav" aria-label="Main">
        <Link href="/" className="logo" aria-label="Off Beat home">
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
        {page === "home" ? (
          <Link href="/studio" className="btn btn-primary">
            Make clips
          </Link>
        ) : (
          <Link href="/" className="btn">
            Home
          </Link>
        )}
      </nav>
    </header>
  );
}
