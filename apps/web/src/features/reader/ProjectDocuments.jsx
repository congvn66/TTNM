import { useEffect, useRef, useState } from "react";
import {
  DndContext,
  MouseSensor,
  TouchSensor,
  KeyboardSensor,
  closestCenter,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import {
  SortableContext,
  useSortable,
  sortableKeyboardCoordinates,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { documentFormat, StatusDot } from "./Home.jsx";
import { useDocumentLayout } from "./useDocumentLayout.js";

function DocumentRow({
  report,
  selected,
  onOpen,
  actions,
  Menu,
  moveUp,
  moveDown,
  suppressClickUntil,
  dropSide,
}) {
  const reducedMotion = Boolean(
    window.matchMedia?.("(prefers-reduced-motion: reduce)").matches,
  );
  const {
    attributes,
    listeners,
    setNodeRef,
    setActivatorNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({
    id: report.id,
    animateLayoutChanges: () => false,
    transition: reducedMotion
      ? null
      : { duration: 200, easing: "cubic-bezier(.2,.8,.2,1)" },
  });
  const active = report.id === selected?.id;
  const label = report.file_name.replace(/\.pdf$/i, "");
  const style = {
    transform: CSS.Transform.toString(transform),
    transition,
    zIndex: isDragging ? 3 : undefined,
  };
  return (
    <li
      ref={setNodeRef}
      data-report-id={report.id}
      style={style}
      className={`rd-side-row rd-document-row${isDragging ? " is-dragging" : ""}${dropSide ? ` drop-${dropSide}` : ""}`}
    >
      <button
        {...attributes}
        {...listeners}
        ref={setActivatorNodeRef}
        type="button"
        className={`rd-side-item${active ? " active" : ""}`}
        aria-current={active ? "page" : undefined}
        aria-label={label}
        aria-description="Kéo để sắp xếp trong dự án. Alt và phím mũi tên lên hoặc xuống để đổi vị trí."
        title={report.file_name}
        onClick={() => {
          if (Date.now() >= suppressClickUntil.current) onOpen(report.id);
        }}
        onKeyDown={(event) => {
          if (event.altKey && ["ArrowUp", "ArrowDown"].includes(event.key)) {
            event.preventDefault();
            event.stopPropagation();
            (event.key === "ArrowUp" ? moveUp : moveDown)?.();
          } else listeners?.onKeyDown?.(event);
        }}
      >
        <span
          className={`rd-document-type ${documentFormat(report).toLowerCase()}`}
          aria-hidden="true"
        >
          {documentFormat(report) === "WORD"
            ? "W"
            : documentFormat(report) === "EXCEL"
              ? "X"
              : documentFormat(report)}
        </span>
        <span className="rd-side-label">{label}</span>
        <StatusDot report={report} />
      </button>
      <Menu
        floating
        className="rd-side-row-menu"
        label={`Tùy chọn ${report.file_name}`}
        items={[
          { label: "Đưa lên", disabled: !moveUp, onClick: moveUp },
          { label: "Đưa xuống", disabled: !moveDown, onClick: moveDown },
          actions && {
            label: "Đổi tên",
            onClick: () => actions.renameReport(report),
          },
          actions && {
            label: "Xóa",
            danger: true,
            onClick: () => actions.deleteReport(report),
          },
        ]}
      />
    </li>
  );
}

const verticalOnly = ({ transform }) => ({ ...transform, x: 0 });
const keyboardCodes = { start: ["Space"], cancel: ["Escape"], end: ["Space"] };
const instructions = {
  draggable:
    "Nhấn dấu cách để bắt đầu sắp xếp, phím lên xuống để chọn vị trí, dấu cách để thả hoặc Escape để hủy. Có thể dùng Alt và mũi tên lên xuống, hoặc menu tài liệu. Nhấn Enter để mở tài liệu.",
};

/** All legacy folder contents appear flat. A sorting context never crosses its project. */
export function ProjectDocuments({
  reports,
  selected,
  onOpen,
  actions,
  Menu,
  projectId,
  scope,
  visibleIds = null,
}) {
  const listRef = useRef(null);
  const suppressClickUntil = useRef(0);
  const layout = useDocumentLayout(reports, scope, projectId, listRef);
  const shown = visibleIds
    ? layout.ordered.filter((report) => visibleIds.has(report.id))
    : layout.ordered;
  const [activeId, setActiveId] = useState(null);
  const [overId, setOverId] = useState(null);
  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, {
      activationConstraint: { delay: 180, tolerance: 6 },
    }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
      keyboardCodes,
    }),
  );
  const finish = () => {
    suppressClickUntil.current = Date.now() + 200;
    setActiveId(null);
    setOverId(null);
  };
  useEffect(() => {
    setActiveId(null);
    setOverId(null);
  }, [scope, projectId]);
  const collision = (args) => {
    const point = args.pointerCoordinates;
    const box = listRef.current?.getBoundingClientRect();
    if (
      point &&
      box &&
      (point.x < box.left ||
        point.x > box.right ||
        point.y < box.top ||
        point.y > box.bottom)
    )
      return [];
    return closestCenter(args);
  };
  return (
    <DndContext
      key={`${scope}:${projectId}`}
      sensors={sensors}
      collisionDetection={collision}
      modifiers={[verticalOnly]}
      accessibility={{
        screenReaderInstructions: instructions,
        announcements: {
          onDragStart: ({ active }) =>
            `Đang kéo ${reports.find((item) => item.id === active.id)?.file_name ?? "tài liệu"}.`,
          onDragOver: () => undefined,
          onDragEnd: () => undefined,
          onDragCancel: () => "Đã hủy thay đổi vị trí tài liệu.",
        },
      }}
      onDragStart={({ active }) => setActiveId(active.id)}
      onDragOver={({ over }) => setOverId(over?.id ?? null)}
      onDragCancel={finish}
      onDragEnd={({ active, over }) => {
        if (over && active.id !== over.id) {
          const from = shown.findIndex((item) => item.id === active.id),
            to = shown.findIndex((item) => item.id === over.id);
          if (from >= 0 && to >= 0) layout.move(active.id, over.id, from < to);
        }
        finish();
      }}
    >
      <p className="rd-visually-hidden" role="status" aria-live="polite">
        {layout.announcement}
      </p>
      <SortableContext
        items={shown.map((report) => report.id)}
        strategy={verticalListSortingStrategy}
      >
        <ul
          ref={listRef}
          className={`rd-side-group-list rd-document-list${activeId ? " sorting-documents" : ""}`}
          aria-label="Tài liệu trong dự án"
        >
          {shown.map((report, index) => (
            <DocumentRow
              key={report.id}
              report={report}
              selected={selected}
              onOpen={onOpen}
              actions={actions}
              Menu={Menu}
              suppressClickUntil={suppressClickUntil}
              moveUp={
                index > 0
                  ? () => layout.move(report.id, shown[index - 1].id)
                  : null
              }
              moveDown={
                index < shown.length - 1
                  ? () => layout.move(report.id, shown[index + 1].id, true)
                  : null
              }
              dropSide={
                overId === report.id && activeId !== report.id
                  ? shown.findIndex((item) => item.id === activeId) < index
                    ? "after"
                    : "before"
                  : null
              }
            />
          ))}
          {!reports.length && (
            <li>
              <p className="rd-side-empty rd-side-group-empty">
                Dự án đang trống
              </p>
            </li>
          )}
        </ul>
      </SortableContext>
    </DndContext>
  );
}
