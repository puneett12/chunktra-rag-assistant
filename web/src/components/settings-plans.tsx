/**
 * Samples, to show how this part of a product would look. Nothing here is
 * connected to anything: there are no paid plans and no payments.
 */

const PLANS = [
  { name: "Free", price: "$0", who: "For trying it out", has: ["1 person", "100 documents", "50 questions a day"] },
  { name: "Pro", price: "$12", who: "For one busy person", has: ["1 person", "2,000 documents", "Unlimited questions", "Renewal reviews"] },
  { name: "Team", price: "$30", who: "For a department", has: ["Up to 25 people", "20,000 documents", "Unlimited questions", "Renewal reviews", "Access by role and an audit log"] },
];

const INVOICES = [
  ["SAMPLE-003", "1 December 2026", "$12.00"],
  ["SAMPLE-002", "1 November 2026", "$12.00"],
  ["SAMPLE-001", "1 October 2026", "$12.00"],
];

function Sample({ children }: { children: React.ReactNode }) {
  return (
    <p role="note" className="mt-4 rounded-xl border border-warning/50 px-4 py-3 text-sm">
      <strong className="font-medium text-warning">Sample only.</strong> {children}
    </p>
  );
}

export function Plans() {
  return (
    <>
      <Sample>Chunktra has no paid plans. It is free, and everything in it already works for you. These show how pricing could look.</Sample>
      <ul aria-label="Sample plans" className="mt-8 grid gap-8 sm:grid-cols-3 sm:gap-0 sm:divide-x">
        {PLANS.map((p) => (
          <li key={p.name} className="sm:px-6 sm:first:pl-0 sm:last:pr-0">
            <h3 className="font-heading text-xl">{p.name}</h3>
            <p className="text-sm text-muted-foreground">{p.who}</p>
            <p className="mt-4">
              <span className="font-heading text-4xl">{p.price}</span>
              <span className="text-sm text-muted-foreground"> a month</span>
            </p>
            <ul className="mt-5 space-y-2 text-sm">
              {p.has.map((h) => (
                <li key={h}>{h}</li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </>
  );
}

export function Billing() {
  return (
    <>
      <Sample>You are not being charged, and Chunktra never asks for card details. This is what a customer on the sample Pro plan would see.</Sample>
      <dl className="mt-8 grid grid-cols-[auto_minmax(0,1fr)] gap-x-10 gap-y-3">
        <dt className="text-muted-foreground">Plan</dt>
        <dd>Pro (sample)</dd>
        <dt className="text-muted-foreground">Next payment</dt>
        <dd>$12.00 on 1 January 2027 (sample)</dd>
      </dl>
      <h3 className="mt-10 font-heading text-xl">Sample invoices</h3>
      <table className="mt-4 w-full text-sm tabular-nums">
        <thead className="text-left text-muted-foreground">
          <tr className="border-b">
            <th className="py-2 font-normal">Number</th>
            <th className="py-2 font-normal">Date</th>
            <th className="py-2 text-right font-normal">Amount</th>
          </tr>
        </thead>
        <tbody>
          {INVOICES.map(([number, date, amount]) => (
            <tr key={number} className="border-b">
              <td className="py-3">{number}</td>
              <td className="py-3">{date}</td>
              <td className="py-3 text-right">{amount}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
