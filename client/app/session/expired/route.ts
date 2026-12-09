import { redirect } from "next/navigation";

import { clearSession } from "@/lib/session";

// A rejected access cookie ends here: a render cannot delete cookies, and without this the proxy would send /sign-in back to /.
export async function GET(): Promise<never> {
  await clearSession();
  redirect("/sign-in");
}
