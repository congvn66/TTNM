"""One owner-fenced, bounded SQL projection of complete question/answer turns."""

from uuid import UUID
from .connections import connection
from .message_projection import project_messages

QUERY = """WITH options AS (
    SELECT %s::bigint AS before_cursor,%s::bigint AS after_cursor,%s::integer AS page_limit
), authorized AS MATERIALIZED (
    SELECT DISTINCT c.id AS chat_id,d.id AS document_id,c.owner_id
      FROM chats c JOIN chat_documents cd ON cd.chat_id=c.id
      JOIN document_versions dv ON dv.id=cd.document_version_id JOIN documents d ON d.id=dv.document_id
     WHERE c.id=%s AND c.owner_id=%s AND d.id=%s AND d.owner_id=c.owner_id
       AND c.deleted_at IS NULL AND d.deleted_at IS NULL
), replies AS MATERIALIZED (
    SELECT m.id,m.chat_id,m.sequence_no,m.reply_to_message_id
      FROM messages m JOIN authorized a ON a.chat_id=m.chat_id
      JOIN answer_revisions ar ON ar.id=m.current_answer_revision_id AND ar.chat_id=m.chat_id
     WHERE m.role='assistant' AND ar.question_context->>'document_id'=a.document_id::text
), scoped AS MATERIALIZED (
    SELECT r.id,coalesce(parent.sequence_no,r.sequence_no) AS turn_sequence,coalesce(parent.id,r.id) AS turn_id
      FROM replies r LEFT JOIN messages parent ON parent.id=r.reply_to_message_id AND parent.chat_id=r.chat_id AND parent.role='user'
    UNION
    SELECT parent.id,parent.sequence_no,parent.id FROM replies r
      JOIN messages parent ON parent.id=r.reply_to_message_id AND parent.chat_id=r.chat_id AND parent.role='user'
), turns AS MATERIALIZED (
    SELECT DISTINCT turn_sequence,turn_id FROM scoped
), page_candidates AS (
    SELECT t.* FROM turns t CROSS JOIN options o
     WHERE (o.before_cursor IS NULL OR t.turn_sequence<o.before_cursor)
       AND (o.after_cursor IS NULL OR t.turn_sequence>o.after_cursor)
     ORDER BY CASE WHEN o.after_cursor IS NOT NULL THEN t.turn_sequence END ASC,t.turn_sequence DESC
     LIMIT (SELECT page_limit+1 FROM options)
), page_turns AS MATERIALIZED (
    SELECT t.* FROM page_candidates t CROSS JOIN options o
     ORDER BY CASE WHEN o.after_cursor IS NOT NULL THEN t.turn_sequence END ASC,t.turn_sequence DESC
     LIMIT (SELECT page_limit FROM options)
), watched AS (
    SELECT DISTINCT s.turn_id FROM scoped s JOIN replies r ON r.id=s.id WHERE r.id=ANY(%s::uuid[])
), chosen AS (
    SELECT s.id FROM scoped s WHERE s.turn_id IN(SELECT turn_id FROM page_turns)
       OR s.turn_id IN(SELECT turn_id FROM watched)
), page AS (
    SELECT (SELECT count(*) FROM page_candidates)>o.page_limit AS has_more,
           (SELECT min(turn_sequence) FROM page_turns) AS next_before_sequence,
           coalesce((SELECT max(turn_sequence) FROM page_turns),o.after_cursor,0) AS latest_sequence,
           CASE WHEN o.after_cursor IS NOT NULL THEN 'newer' WHEN o.before_cursor IS NOT NULL THEN 'older' ELSE 'recent' END AS direction,
           (SELECT encode(sha256(convert_to(coalesce(string_agg(
                m.id::text||':'||coalesce(m.current_answer_revision_id::text,'')||':'||m.status||':'||m.needs_update::text||':'||m.content,'|' ORDER BY m.sequence_no),''),'UTF8')),'hex')
              FROM messages m JOIN scoped s ON s.id=m.id) AS conversation_revision
      FROM options o
)
SELECT page.has_more,page.next_before_sequence,page.latest_sequence,page.direction,page.conversation_revision,
       m.id,m.role,m.content,m.reply_to_message_id,m.sequence_no,m.status,m.needs_update,m.created_at,m.updated_at,m.current_answer_revision_id,
       ar.id AS answer_id,ar.revision_no,ar.answer_status,ar.question_context,ar.operation,ar.result,ar.answer_text,ar.assessment,
       ar.input_data_revision,ar.created_at AS answer_created_at,
       job.id AS job_id,CASE WHEN m.status='processing' AND job.status IN('queued','running') THEN job.status ELSE NULL END AS processing_stage
  FROM authorized a CROSS JOIN page LEFT JOIN chosen ch ON true LEFT JOIN messages m ON m.id=ch.id AND m.chat_id=a.chat_id
  LEFT JOIN answer_revisions ar ON ar.id=m.current_answer_revision_id AND ar.chat_id=m.chat_id
  LEFT JOIN LATERAL(SELECT j.id,j.status FROM jobs j WHERE m.role='assistant' AND j.owner_id=a.owner_id AND j.chat_id=a.chat_id
      AND j.kind='answer_question' AND j.payload->>'assistant_message_id'=m.id::text ORDER BY j.created_at DESC LIMIT 1) job ON true
 ORDER BY m.sequence_no ASC NULLS LAST"""


class PostgresConversationStore:
    def __init__(self, database_url, owner_id):
        self.database_url = database_url
        self.owner_id = UUID(str(owner_id))

    def page(
        self,
        *,
        chat_id,
        document_id,
        limit=30,
        before_sequence=None,
        after_sequence=None,
        watch_ids=(),
    ):
        if (
            not 1 <= limit <= 100
            or before_sequence is not None
            and not 1 <= before_sequence <= 9223372036854775807
            or after_sequence is not None
            and not 0 <= after_sequence <= 9223372036854775807
            or after_sequence is not None
            and before_sequence is not None
            or len(watch_ids) > 20
        ):
            raise ValueError("CONVERSATION_PAGE_INVALID")
        params = (
            before_sequence,
            after_sequence,
            limit,
            UUID(str(chat_id)),
            self.owner_id,
            UUID(str(document_id)),
            [UUID(str(identifier)) for identifier in watch_ids],
        )
        # One SQL statement gives authorization and the page the same snapshot.
        # Autocommit avoids a separate BEGIN/COMMIT network round trip.
        with connection(self.database_url, autocommit=True) as c:
            rows = c.execute(QUERY, params).fetchall()
        if not rows:
            return None
        messages = [row for row in rows if row["id"] is not None]
        revisions = [
            {**row, "id": row["answer_id"], "created_at": row["answer_created_at"]}
            for row in messages
            if row["answer_id"]
        ]
        has_more = bool(rows[0]["has_more"])
        return {
            "messages": project_messages(messages, revisions, include_sequence=True),
            "has_more": has_more,
            "direction": rows[0]["direction"],
            "latest_sequence": int(rows[0]["latest_sequence"]),
            "conversation_revision": rows[0]["conversation_revision"],
            "next_before_sequence": (
                int(rows[0]["next_before_sequence"])
                if has_more and after_sequence is None
                else None
            ),
        }
