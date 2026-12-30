import { Empty, Head } from "../../components/ui";

export function CallHistory() {
  return (
    <>
      <Head title="Call history" />
      <section className="card">
        <Empty title="Not built yet">
          <p>There are no calls to show until the voice agent is built (phase 3).</p>
        </Empty>
      </section>
    </>
  );
}
