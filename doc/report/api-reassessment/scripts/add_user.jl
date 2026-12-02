# Creates a user (`claude2` by default, or the first argument) in the database Datastore is configured for, with the same
# SQL as Datastore's console db_add_user (which asks for name, e-mail and password on a
# terminal): the user, its token and its statistics row, in one transaction. The token
# is written to ~/.hydrorisk/<name>.token (mode 600), never printed; only its SHA-256
# hash is stored. The password is random: the API authenticates with the token only.
#
#   julia --project=<Gateway.jl> add_user.jl [name]      (HYDRORISK_DB_* set)
using Datastore, LibPQ, SHA, Random

const NAME  = get(ARGS, 1, "claude2")
const EMAIL = "$(NAME)@hydrorisk.invalid"
out = joinpath(homedir(), ".hydrorisk", "$(NAME).token")
isfile(out) && error("$out exists: the user was created already")

db = get_db()
token = Datastore.getoken()
LibPQ.Connection(db.connection) do conn
    isempty(collect(LibPQ.execute(conn, "SELECT 1 FROM core.users WHERE name = \$1;", (NAME,)))) ||
        error("User $NAME already exists")
    LibPQ.execute(conn, "BEGIN;")
    try
        id = LibPQ.execute(conn, """
            INSERT INTO core.users (name, email, password_hash, created_at)
            VALUES (\$1, \$2, \$3, NOW()) RETURNING id;""",
            (NAME, EMAIL, bytes2hex(sha256(Datastore.getoken()))))[1, 1]
        LibPQ.execute(conn, "UPDATE core.users SET id_hash = \$1 WHERE id = \$2;", (bytes2hex(sha256(string(id))), id))
        tid = LibPQ.execute(conn, "INSERT INTO core.tokens (user_id, token_hash, created_at) VALUES (\$1, \$2, NOW()) RETURNING id;",
                            (id, bytes2hex(sha256(token))))[1, 1]
        LibPQ.execute(conn, "UPDATE core.tokens SET id_hash = \$1 WHERE id = \$2;", (bytes2hex(sha256(string(tid))), tid))
        sid = LibPQ.execute(conn, "INSERT INTO core.stats (user_id, upload_bytes, upload_count) VALUES (\$1, 0, 0) RETURNING id;", (id,))[1, 1]
        LibPQ.execute(conn, "UPDATE core.stats SET id_hash = \$1 WHERE id = \$2;", (bytes2hex(sha256(string(sid))), sid))
        LibPQ.execute(conn, "COMMIT;")
    catch e
        LibPQ.execute(conn, "ROLLBACK;")
        rethrow(e)
    end
end
mkpath(dirname(out))
write(out, token)
chmod(out, 0o600)
println("User $NAME created in $(ENV["HYDRORISK_DB_NAME"]); token in $out")
