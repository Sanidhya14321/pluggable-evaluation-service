import "./style.css";

export const metadata = { title: "Northwind Evaluation" };

export default function Layout({ children }) {
  return (
    <html lang="en"><body>
      <header><a href="/">Northwind Evaluation</a>
        <nav aria-label="Main navigation">
          <a href="/ui/runs">Runs</a>
          <a href="/ui/releases">Releases</a>
          <a href="/playground">Playground</a>
        </nav>
      </header>
      <main>{children}</main>
    </body></html>
  );
}
