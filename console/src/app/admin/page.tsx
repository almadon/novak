import { redirect } from "next/navigation";

/** The old placeholder for a tool catalog. The Catalog page is the real one. */
export default function AdminPage(): never {
  return redirect("/catalog");
}
