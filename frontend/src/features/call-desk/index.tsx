import { Empty, Head } from "../../components/ui";

export function CallDesk() {
  return (
    <>
      <Head title="Call desk" />
      <section className="card">
        <Empty title="Not built yet">
          <p>Live calls need the voice agent (phase 3) and scheduling (phase 5).</p>
        </Empty>
      </section>
    </>
  );
}
