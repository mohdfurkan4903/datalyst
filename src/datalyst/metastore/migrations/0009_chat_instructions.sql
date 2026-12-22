-- A message that only says how to answer later questions ("use cust_addr for a
-- customer's country") is kept in the chat with the status 'noted'.
ALTER TABLE query_history DROP CONSTRAINT IF EXISTS query_history_status_check;
ALTER TABLE query_history ADD CONSTRAINT query_history_status_check
    CHECK (status IN ('success', 'error', 'declined', 'noted'));
