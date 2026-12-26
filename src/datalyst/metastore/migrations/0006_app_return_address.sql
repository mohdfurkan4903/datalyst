-- Where the person was sent when they approved the app: one app can have several
-- addresses. Unknown for apps connected before this.
ALTER TABLE oauth_connections ADD COLUMN redirect_uri text;
