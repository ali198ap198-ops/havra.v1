import { useApiQuery } from "../api/query";
import { FIRST_QUESTIONS, type AppGuide } from "./assistant";

type Props = { onAsk: (question: string) => void; disabled: boolean };

/** "Ny i appen?": questions about how the app works, with written answers
 * for the role. The first ones are shown, all of them open below. */
function AppQuestions({ onAsk, disabled }: Props) {
  const guide = useApiQuery<AppGuide>("/assistant/guide").data;
  if (!guide) return null;

  const button = (text: string) => (
    <button key={text} type="button" className="quick-question" onClick={() => onAsk(text)} disabled={disabled}>
      {text}
    </button>
  );
  return (
    <section className="app-questions" aria-label="Frågor om appen">
      <h2>Ny i appen? Fråga hur den funkar</h2>
      <div className="assistant-quick">{guide.start.slice(0, FIRST_QUESTIONS).map(button)}</div>
      <details>
        <summary>Alla frågor om appen</summary>
        {guide.groups.map((group) => (
          <div key={group.name} className="app-questions-group">
            <h3>{group.name}</h3>
            <div className="assistant-quick">{group.questions.map(button)}</div>
          </div>
        ))}
      </details>
    </section>
  );
}

export default AppQuestions;
