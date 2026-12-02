# Where the results import (post, save.as db) spends its time: the stages of one band,
# timed apart, on the Geneva storm's output (982 472 cells) and on its fields tiled k × k
# (k = 2, 4, 8: up to 6.3·10⁷ cells, the Morges 2 m grid's size); the INSERT's variants;
# parallel writers; the per-band progress update. Run with the daemon idle:
#
#   julia --project=<Daemon.jl> -t 8 post_bench.jl <geneva job folder> <out.json>
#
# Every table it creates is dropped at the end (scratch tables of user claude2, listed in
# metadata.dataset under the category "bench" while they exist).
using Daemon, Statistics
const OsmotiC   = Daemon.OsmotiC
const Datastore = OsmotiC.Datastore
const LibPQ     = Datastore.LibPQ
const HDF5      = OsmotiC.HDF5
const JSON3     = OsmotiC.JSON3

folder, out = ARGS[1], ARGS[2]
db  = OsmotiC.self.db
src = joinpath(folder, "output.h5")
reps = 3
# claude2's id: the scratch tables are its own, deleted at the end
uid = LibPQ.Connection(db.connection) do c
    collect(LibPQ.execute(c, "SELECT id FROM core.users WHERE name = 'claude2';"))[1][1]
end
created = String[]
dropped = Ref(0)

# drop the scratch tables made so far, and their metadata rows
function cleanup!()
    LibPQ.Connection(db.connection) do c
        for t in unique(created)
            LibPQ.execute(c, """DROP TABLE IF EXISTS data."$t";""")
            LibPQ.execute(c, "DELETE FROM metadata.dataset WHERE data_table = \$1 AND user_id = \$2;", (t, uid))
            dropped[] += 1
        end
    end
    empty!(created)
end

# the median of `reps` timings of `f()` [s] (one warm-up call first)
function timed(f; n = reps)
    f()
    return median([@elapsed(f()) for _ in 1:n])
end

# a scratch raster table on a grid of nx × ny cells, with Datastore's own column (lz4)
function scratch(conn, nx, ny; name = "post bench")
    proj = (; nx, ny, x0 = 2.4990e6, y0 = 1.1140e6, dx = 2.0, dy = -2.0, srid = 2056)
    table, rid = Datastore.db_initialize_table(conn, proj, name, uid; category = "bench", format = "raster", usage = "simulation")
    push!(created, table)
    return table, rid
end

# the WKB of a band, as db_push_band_to_table! builds it (its loop, copied)
function wkb_of(mat::AbstractMatrix, g)
    ny, nx = size(mat)
    io = IOBuffer(sizehint = 66 + 4 * nx * ny)
    write(io, UInt8(1), UInt16(0), UInt16(1))
    write(io, Float64(g.dx), Float64(g.dy), Float64(g.x0), Float64(g.y0), 0.0, 0.0)
    write(io, Int32(2056), UInt16(nx), UInt16(ny))
    write(io, UInt8(0x40 | 10), -9999f0)
    row = Vector{Float32}(undef, nx)
    for y in 1:ny
        for x in 1:nx
            v = mat[y, x]
            if isnan(v)
                row[x] = -9999f0
            else
                row[x] = Float32(v)
            end
        end
        write(io, row)
    end
    return take!(io)
end

# one INSERT of a prebuilt WKB, as db_push_band_to_table! sends it
function insert_band(conn, table, wkb; expr = "ST_RastFromWKB(\$1)", col = "rast")
    q = """INSERT INTO data."$table" ($col, start_ts, end_ts) VALUES ($expr, \$2, \$3);"""
    a, b = "2024-06-25T17:00:00", "2024-06-25T17:00:00"
    r = GC.@preserve wkb a b LibPQ.libpq_c.PQexecParams(conn.conn, q, 3, C_NULL,
        Ptr{UInt8}[pointer(wkb), pointer(a), pointer(b)], Cint[length(wkb), 0, 0], Cint[1, 0, 0], Cint(0))
    LibPQ.handle_result(LibPQ.Result(r, conn); throw_error = true)
end

# the size on disk of a table [bytes] and its rows
function table_bytes(conn, table)
    r = collect(LibPQ.execute(conn, """SELECT pg_total_relation_size('data."$table"'), count(*) FROM data."$table";"""))[1]
    return (bytes = r[1], rows = r[2])
end

result = Dict{String,Any}("threads" => Threads.nthreads(), "reps" => reps)

# ── the Geneva output: an item of U, the maxima, and how the file stores them ──────────
U0, attrs_U, layout = HDF5.h5open(src, "r") do f
    grp  = f["set/timeseries/U"]
    item = sort(collect(keys(grp)))[end ÷ 2]
    d    = grp[item]["data"]
    lay  = Dict{String,Any}("item" => item, "size" => size(d), "eltype" => string(eltype(d)))
    try
        lay["chunk"]   = string(HDF5.get_chunk(d))
        lay["filters"] = string(HDF5.get_create_properties(d).filters)
    catch e
        lay["layout_error"] = sprint(showerror, e)
    end
    read(d), Dict(k => HDF5.attrs(grp[item])[k] for k in keys(HDF5.attrs(grp[item]))), lay
end
result["layout"] = layout
println("U item ", layout)
entries = OsmotiC.export_entries()
north   = -1
ϵdry    = 1e-6

# ── the stages of one band, at each size ───────────────────────────────────────────────
sizes = Dict{String,Any}[]
for k in (1, 2, 4, 8)
    U = k == 1 ? U0 : repeat(U0, k, k, 1)
    nx, ny = size(U, 1), size(U, 2)
    cells = nx * ny
    row = Dict{String,Any}("k" => k, "nx" => nx, "ny" => ny, "cells" => cells, "band_MB" => 4 * cells / 1e6)
    # read: the item written as OsmotiC writes output.h5 (gzip 3, HDF5.jl's own chunks), read back
    tmp = tempname() * ".h5"
    HDF5.h5open(tmp, "w") do f
        f["U", compress = 3] = U
    end
    row["read_s"]   = timed(() -> HDF5.h5open(f -> read(f["U"]), tmp, "r"))
    row["h5_MB"]    = filesize(tmp) / 1e6
    rm(tmp)
    # derive: h and v from U (cORIUm's export_value)
    row["derive_h_s"] = timed(() -> OsmotiC.result_values("h", entries["h"], U; north, ϵdry))
    row["derive_v_s"] = timed(() -> OsmotiC.result_values("v", entries["v"], U; north, ϵdry))
    h = OsmotiC.result_values("h", entries["h"], U; north, ϵdry)
    v = OsmotiC.result_values("v", entries["v"], U; north, ϵdry)
    g = (; dx = 2.0, dy = -2.0, x0 = 2.4990e6, y0 = 1.1140e6)
    hb = PermutedDimsArray(h, (2, 1))
    row["wkb_s"] = timed(() -> wkb_of(hb, g))
    wh, wv = wkb_of(hb, g), wkb_of(PermutedDimsArray(v, (2, 1)), g)
    U = nothing; GC.gc()
    LibPQ.Connection(db.connection) do conn
        table, rid = scratch(conn, nx, ny)
        # the template's grid, read before each band
        row["template_select_s"] = timed(() -> LibPQ.execute(conn, """
            SELECT ST_UpperLeftX(rast), ST_UpperLeftY(rast), ST_ScaleX(rast), ST_ScaleY(rast), ST_SkewX(rast),
                   ST_SkewY(rast), ST_SRID(rast), ST_Width(rast), ST_Height(rast) FROM data."$table" WHERE rid = \$1;""", (rid,)))
        # the INSERT as Datastore sends it: a depth band (mostly dry, zeros) and a speed band
        row["insert_h_s"] = timed(() -> insert_band(conn, table, wh))
        row["insert_v_s"] = timed(() -> insert_band(conn, table, wv))
        tb = table_bytes(conn, table)
        row["stored_MB_per_band"] = tb.bytes / 1e6 / (tb.rows - 1)
        # the whole of db_push_band_to_table! (select, WKB, INSERT)
        row["push_h_s"] = timed(() -> Datastore.db_push_band_to_table!(conn, table, rid, hb, ["2024-06-25T17:00:00", "2024-06-25T17:00:00"]))
        # variants of the INSERT, the same bands
        LibPQ.execute(conn, "SET synchronous_commit = off;")
        row["insert_h_async_commit_s"] = timed(() -> insert_band(conn, table, wh))
        LibPQ.execute(conn, "SET synchronous_commit = on;")
        t2, _ = scratch(conn, nx, ny)
        LibPQ.execute(conn, """ALTER TABLE data."$t2" ALTER COLUMN rast SET STORAGE EXTERNAL;""")
        row["insert_h_uncompressed_s"] = timed(() -> insert_band(conn, t2, wh))
        row["insert_v_uncompressed_s"] = timed(() -> insert_band(conn, t2, wv))
        LibPQ.execute(conn, """CREATE TABLE data."bench_bytea_$k" (rid SERIAL, b bytea COMPRESSION lz4, start_ts TEXT, end_ts TEXT);""")
        row["insert_h_bytea_s"] = timed(() -> insert_band(conn, "bench_bytea_$k", wh; expr = "\$1", col = "b"))
        LibPQ.execute(conn, """CREATE UNLOGGED TABLE data."bench_unlogged_$k" (rid SERIAL, rast raster COMPRESSION lz4, start_ts TEXT, end_ts TEXT);""")
        row["insert_h_unlogged_s"] = timed(() -> insert_band(conn, "bench_unlogged_$k", wh))
        LibPQ.execute(conn, """DROP TABLE data."bench_bytea_$k"; DROP TABLE data."bench_unlogged_$k";""")
    end
    # parallel writers: n sessions inserting the depth band at once [bands per s]
    for n in (1, 2, 4)
        tables = LibPQ.Connection(c -> [first(scratch(c, nx, ny)) for _ in 1:n], db.connection)
        conns  = [LibPQ.Connection(db.connection) for _ in 1:n]
        bands  = 4
        t = @elapsed begin
            tasks = [Threads.@spawn(for _ in 1:bands; insert_band(conns[i], tables[i], wh); end) for i in 1:n]
            foreach(wait, tasks)
        end
        foreach(close, conns)
        row["writers_$(n)_bands_per_s"] = n * bands / t
    end
    println(JSON3.write(row))
    push!(sizes, row)
    cleanup!()
    h = v = wh = wv = hb = nothing; GC.gc()
end
result["sizes"] = sizes

# ── the per-band progress update (Datastore's upsert_task_in_db!, a connection each) ───
id_hash = basename(rstrip(folder, '/'))
row = LibPQ.Connection(c -> collect(LibPQ.execute(c, """SELECT t.percent, t.step FROM processing.tasks t JOIN processing.jobs j
          ON j.id = t.job_id WHERE j.id_hash = \$1 AND t.name = 'post';""", (id_hash,)))[1], db.connection)
result["progress_update_s"] = timed(() -> Datastore.upsert_task_in_db!(id_hash, db; name = "post", percent = row[1], step = row[2]); n = 20)
result["connect_s"] = timed(() -> close(LibPQ.Connection(db.connection)); n = 20)

# ── post end to end on the Geneva output, as the daemon runs it ────────────────────────
job = Daemon.JLD2.load(joinpath(folder, "$(id_hash).jld2"), "job")
before = LibPQ.Connection(c -> Set(r[1] for r in LibPQ.execute(c, "SELECT data_table FROM metadata.dataset WHERE user_id = \$1;", (uid,))), db.connection)
function made()
    now_ = LibPQ.Connection(c -> Set(r[1] for r in LibPQ.execute(c, "SELECT data_table FROM metadata.dataset WHERE user_id = \$1;", (uid,))), db.connection)
    return collect(setdiff(now_, before))
end
hooks = OsmotiC.Hooks(progress = (task, p, step) -> Datastore.upsert_task_in_db!(id_hash, db; name = task, percent = p, step = step))
e2e = Dict{String,Any}("results" => job.save["results"])
e2e["post_with_progress_s"] = @elapsed OsmotiC.postprocessing(job; io = devnull, hooks = hooks)
append!(created, made()); before = union(before, created)
e2e["post_without_progress_s"] = @elapsed OsmotiC.postprocessing(job; io = devnull)
append!(created, made())
Datastore.upsert_task_in_db!(id_hash, db; name = "post", percent = row[1], step = row[2])   # as it was
result["end_to_end_geneva"] = e2e
println(JSON3.write(e2e))

# ── cleanup: every table made here, and its metadata row ───────────────────────────────
cleanup!()
result["dropped_tables"] = dropped[]
open(out, "w") do io
    JSON3.pretty(io, result)
end
println("written ", out)
