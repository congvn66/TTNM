import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

// No raw HTML or remote images. Source content cannot start a network request.
const components = {
  a: ({ children, href }) =>
    href ? (
      <a href={href} target="_blank" rel="noopener noreferrer">
        {children}
      </a>
    ) : (
      <span>{children}</span>
    ),
  img: ({ alt }) => (
    <span className="rd-markdown-image">
      Ảnh trong tài liệu{alt ? `: ${alt}` : ""}
    </span>
  ),
  table: ({ children }) => (
    <div className="rd-native-table-scroll">
      <table>{children}</table>
    </div>
  ),
};

export default function MarkdownProse({ text }) {
  return (
    <Markdown remarkPlugins={[remarkGfm]} components={components} skipHtml>
      {String(text ?? "")}
    </Markdown>
  );
}
