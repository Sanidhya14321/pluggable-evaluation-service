import { redirect } from "next/navigation";
import { session } from "../../lib/auth.js";
import Conversation from "./conversation.jsx";

export default async function Playground() {
  if (!(await session())?.user?.id) redirect("/api/auth/signin?callbackUrl=/playground");
  return <section>
    <h1>Assistant playground</h1>
    <Conversation />
  </section>;
}
