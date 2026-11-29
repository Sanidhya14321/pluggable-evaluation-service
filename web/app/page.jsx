import { session } from "../lib/auth.js";

export default async function Home() {
  const reviewer = (await session())?.user?.id;
  return (
    <section>
      <h1>Evaluation reports</h1>
      <p>Review target runs, release decisions, and the evidence behind each check.</p>
      {reviewer ? <a className="button" href="/ui/runs">View runs</a>
        : <a className="button" href="/api/auth/signin?callbackUrl=/ui/runs">Sign in with GitHub</a>}
    </section>
  );
}
