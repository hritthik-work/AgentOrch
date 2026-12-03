export default function ChatHistory() {
  return (
    <nav aria-label="Saved conversations" className="flex flex-col gap-2">
      {props.sessions.length === 0 && <p>Your saved conversations will appear here.</p>}
      {props.sessions.map(session => (
        <button key={session.id} className="rounded border p-2 text-left"
          onClick={() => callAction({name: "view_history", payload: {id: session.id}})}>
          {session.title}
        </button>
      ))}
    </nav>
  );
}
