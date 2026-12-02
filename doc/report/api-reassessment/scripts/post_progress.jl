# post end to end on the Geneva storm's output, warm, with and without the per-band
# progress update the daemon makes (Datastore.upsert_task_in_db!, a connection each),
# alternated: without, with, without, with, after a warm-up. The result datasets it makes
# are dropped. julia --project=<Daemon.jl> -t 8 post_progress.jl <job folder> <out.json>
using Daemon
const OsmotiC = Daemon.OsmotiC; const Datastore = OsmotiC.Datastore; const LibPQ = Datastore.LibPQ
folder, out = ARGS[1], ARGS[2]
db = OsmotiC.self.db
id_hash = basename(rstrip(folder, '/'))
job = Daemon.JLD2.load(joinpath(folder, "$(id_hash).jld2"), "job")
uid = job.info["usr"]["id"]
tables() = LibPQ.Connection(c -> Set(r[1] for r in LibPQ.execute(c, "SELECT data_table FROM metadata.dataset WHERE user_id = \$1;", (uid,))), db.connection)
before = tables()
row = LibPQ.Connection(c -> collect(LibPQ.execute(c, """SELECT t.percent, t.step FROM processing.tasks t JOIN processing.jobs j
          ON j.id = t.job_id WHERE j.id_hash = \$1 AND t.name = 'post';""", (id_hash,)))[1], db.connection)
calls = Ref(0)
hooks = OsmotiC.Hooks(progress = (task, p, step) -> (calls[] += 1; Datastore.upsert_task_in_db!(id_hash, db; name = task, percent = p, step = step)))
OsmotiC.postprocessing(job; io = devnull)                     # warm-up (compile)
times = Dict("without" => Float64[], "with" => Float64[])
for k in 1:2
    push!(times["without"], @elapsed OsmotiC.postprocessing(job; io = devnull))
    calls[] = 0
    push!(times["with"], @elapsed OsmotiC.postprocessing(job; io = devnull, hooks = hooks))
end
Datastore.upsert_task_in_db!(id_hash, db; name = "post", percent = row[1], step = row[2])
made = setdiff(tables(), before)
LibPQ.Connection(db.connection) do c
    for t in made
        LibPQ.execute(c, """DROP TABLE IF EXISTS data."$t";""")
        LibPQ.execute(c, "DELETE FROM metadata.dataset WHERE data_table = \$1 AND user_id = \$2;", (t, uid))
    end
end
res = Dict("times_s" => times, "progress_calls_per_post" => calls[], "dropped" => length(made), "results" => job.save["results"])
open(io -> OsmotiC.JSON3.pretty(io, res), out, "w")
println(OsmotiC.JSON3.write(res))
