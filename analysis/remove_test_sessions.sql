CREATE TEMP TABLE test_conversations AS
    SELECT c.id FROM conversations c JOIN sessions s ON s.id = c.session_id WHERE s.number IN (0, 1);

DELETE FROM judge_calls WHERE message_id IN
    (SELECT id FROM messages WHERE conversation_id IN (SELECT id FROM test_conversations));
DELETE FROM candidates WHERE message_id IN
    (SELECT id FROM messages WHERE conversation_id IN (SELECT id FROM test_conversations));
DELETE FROM messages WHERE conversation_id IN (SELECT id FROM test_conversations);
DELETE FROM ratings WHERE conversation_id IN (SELECT id FROM test_conversations);
DELETE FROM conversations WHERE id IN (SELECT id FROM test_conversations);
DELETE FROM sessions WHERE number IN (0, 1);
