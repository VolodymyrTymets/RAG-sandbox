// An answer is text written by a model, so it is not trusted (RAG-4.6, ADR-125). react-markdown shows raw HTML as text and
// drops `javascript:` links; images are left out, because loading one would send a request off this machine (P1).
import Markdown, { type Components, type Options } from "react-markdown";

const DISALLOWED: Options["disallowedElements"] = ["img"];

const components: Components = {
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer" className="underline">
      {children}
    </a>
  ),
};

export function AnswerMarkdown({ text }: { text: string }) {
  return (
    <div className="answer">
      <Markdown disallowedElements={DISALLOWED} components={components}>
        {text}
      </Markdown>
    </div>
  );
}
