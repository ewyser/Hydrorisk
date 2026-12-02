# post end to end at the Morges grid's size: the Geneva storm's output tiled 8 × 8
# (8128 × 7736 = 6.3·10⁷ cells, Morges 2 m: 8550 × 8150), its first `n` time steps and its
# maxima, posted to the database as the daemon does it (its per-band progress update
# included), the same five results (h, v, hmax, vhmax, tmax). The result datasets are
# dropped at the end.
#
#   julia --project=<Daemon.jl> -t 8 post_morges.jl <geneva job folder> <n> <out.json>
using Daemon
const OsmotiC = Daemon.OsmotiC; const Datastore = OsmotiC.Datastore; const LibPQ = Datastore.LibPQ
const HDF5 = OsmotiC.HDF5; const JSON3 = OsmotiC.JSON3
folder, n, out = ARGS[1], parse(Int, ARGS[2]), ARGS[3]
k = 8
db = OsmotiC.self.db
id_hash = basename(rstrip(folder, '/'))
job = Daemon.JLD2.load(joinpath(folder, "$(id_hash).jld2"), "job")
uid = job.info["usr"]["id"]
dst = joinpath(mktempdir(), "output.h5")

# the tiled output file: `where` with the grid k times larger, n items of U, the maxima
t_write = @elapsed HDF5.h5open(joinpath(folder, "output.h5"), "r") do s
    HDF5.h5open(dst, "w") do d
        w = HDF5.create_group(d, "where")
        for (a, v) in pairs(HDF5.attrs(s["where"]))
            HDF5.attrs(w)[a] = v
        end
        nx, ny = HDF5.attrs(s["where"])["xsize"], HDF5.attrs(s["where"])["ysize"]
        HDF5.attrs(w)["xsize"], HDF5.attrs(w)["ysize"] = k * nx, k * ny
        c = HDF5.create_group(w, "coordinates")
        for (name, m) in (("xv", k * nx + 1), ("yv", k * ny + 1), ("xc", k * nx), ("yc", k * ny))
            v0 = read(s["where/coordinates/$name"])
            step = v0[2] - v0[1]
            c[name] = [v0[1] + step * (i - 1) for i in 1:m]
        end
        ts = HDF5.create_group(HDF5.create_group(d, "set"), "timeseries")
        U = HDF5.create_group(ts, "U")
        for item in sort(collect(keys(s["set/timeseries/U"])))[1:n]
            g = HDF5.create_group(U, item)
            g["data", compress = 3] = repeat(read(s["set/timeseries/U/$item/data"]), k, k, 1)
            for (a, v) in pairs(HDF5.attrs(s["set/timeseries/U/$item"]))
                HDF5.attrs(g)[a] = v
            end
        end
        mx = HDF5.create_group(d["set"], "maxima")
        for field in ("Umax", "tmax")
            g = HDF5.create_group(mx, field)
            a = read(s["set/maxima/$field/data"])
            g["data", compress = 3] = ndims(a) == 3 ? repeat(a, k, k, 1) : repeat(a, k, k)
            for (a_, v) in pairs(HDF5.attrs(s["set/maxima/$field"]))
                HDF5.attrs(g)[a_] = v
            end
        end
    end
end
println("tiled output written in $(round(t_write, digits = 1)) s: $(round(filesize(dst) / 1e6, digits = 1)) MB")

tables() = LibPQ.Connection(c -> Set(r[1] for r in LibPQ.execute(c, "SELECT data_table FROM metadata.dataset WHERE user_id = \$1;", (uid,))), db.connection)
before = tables()
row = LibPQ.Connection(c -> collect(LibPQ.execute(c, """SELECT t.percent, t.step FROM processing.tasks t JOIN processing.jobs j
          ON j.id = t.job_id WHERE j.id_hash = \$1 AND t.name = 'post';""", (id_hash,)))[1], db.connection)
calls = Ref(0)
hooks = OsmotiC.Hooks(progress = (task, p, step) -> (calls[] += 1; Datastore.upsert_task_in_db!(id_hash, db; name = task, percent = p, step = step)))
job.dest.root, job.dest.output = dirname(dst), basename(dst)
peak = Ref(0.0)
sampler = @async while true
    peak[] = max(peak[], Sys.maxrss() / 1e9)
    sleep(0.5)
end
t_post = @elapsed OsmotiC.postprocessing(job; io = devnull, hooks = hooks)
Datastore.upsert_task_in_db!(id_hash, db; name = "post", percent = row[1], step = row[2])
made = setdiff(tables(), before)
stored = LibPQ.Connection(c -> sum(collect(LibPQ.execute(c, "SELECT pg_total_relation_size(format('data.%I', \$1::text));", (t,)))[1][1] for t in made), db.connection)
LibPQ.Connection(db.connection) do c
    for t in made
        LibPQ.execute(c, "DELETE FROM metadata.dataset WHERE data_table = \$1 AND user_id = \$2;", (t, uid))   # its trigger drops the table
    end
end
rm(dirname(dst); recursive = true)
res = Dict("cells" => k^2 * 982472, "items" => n, "bands" => 2n + 3, "post_s" => t_post, "per_band_s" => t_post / (2n + 3),
           "progress_calls" => calls[], "stored_MB" => stored / 1e6, "max_rss_GB" => peak[], "write_tiled_s" => t_write,
           "threads" => Threads.nthreads(), "results" => job.save["results"], "dropped" => length(made))
open(io -> JSON3.pretty(io, res), out, "w")
println(JSON3.write(res))
