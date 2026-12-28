# ping -> Vista steps. NOT part of Vista: this is the three lines the *other*
# side of the pipe writes, in whatever language it likes, to speak the step
# contract. Nothing in src/vista knows ping exists.
#
#   ping 1.1.1.1 | awk -f examples/ping-to-steps.awk | uv run vista serve --source jsonl -
#
# One reply line in, one step out: the round-trip time is the observation, the
# TTL and the sequence number are what ping knew after it.
/time=/ {
    rtt = ""; ttl = ""; seq = ""
    for (i = 1; i <= NF; i++) {
        if ($i ~ /^time=/)     { split($i, a, "="); rtt = a[2] }
        if ($i ~ /^ttl=/)      { split($i, a, "="); ttl = a[2] }
        if ($i ~ /^icmp_seq=/) { split($i, a, "="); seq = a[2] }
    }
    if (rtt == "" || seq == "") next
    printf "{\"stage\":\"ping\",\"step\":%d,\"t\":\"seq %d\",", seq, seq
    printf "\"values\":{\"observation\":%s},\"state\":{\"ttl\":%s}}\n", rtt, ttl
    fflush()
}
# A reply that never came is a real event, and it is not a stall: ping says so
# on its own line. The step carries a null observation -- the packet was sent
# and nothing came back -- rather than being left out, which would draw a gap
# that looked like Vista missing a point.
/Request timeout for icmp_seq/ {
    for (i = 1; i <= NF; i++) if ($i ~ /^[0-9]+$/) seq = $i
    printf "{\"stage\":\"ping\",\"step\":%d,\"t\":\"seq %d\",", seq, seq
    printf "\"values\":{\"observation\":null},\"state\":{}}\n"
    fflush()
}
