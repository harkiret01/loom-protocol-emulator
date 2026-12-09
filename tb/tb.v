// Replays a stimulus file (one line per clock) into loom_core and dumps the state after every edge.
// Line format (hex, 80 bits): {pin_ext[23:0], 6'b0, reset, we, 7'b0, re, addr[7:0], wdata[31:0]}
// reset = 1 holds rst_n low for that clock (a reset in the middle of a run).
`timescale 1ns/1ps
module tb;
    reg clk = 0, rst_n = 0, we = 0, re = 0;
    reg [7:0] addr = 0;
    reg [31:0] wdata = 0;
    reg [23:0] pin_ext = 24'hFFFFFF;
    wire [31:0] rdata;
    wire [23:0] pin_out, pin_oe, level;
    wire [7:0] irq;
    loom_core dut (.clk(clk), .rst_n(rst_n), .we(we), .re(re), .addr(addr), .wdata(wdata), .rdata(rdata),
                   .pin_ext(pin_ext), .pin_out(pin_out), .pin_oe(pin_oe), .level(level), .irq(irq));
    reg [79:0] stim [0:400000];
    integer n, k, fd;
    reg [8*256-1:0] sfile, dfile;
    initial begin
        if (!$value$plusargs("stim=%s", sfile)) $fatal(1, "need +stim=");
        if (!$value$plusargs("dump=%s", dfile)) $fatal(1, "need +dump=");
        if (!$value$plusargs("n=%d", n)) $fatal(1, "need +n=");
        $readmemh(sfile, stim, 0, n - 1);
        fd = $fopen(dfile, "w");
        #5 clk = 1; #5 clk = 0;            // one reset edge
        rst_n = 1;
        for (k = 0; k < n; k = k + 1) begin
            {pin_ext, we, re, addr, wdata} = {stim[k][79:56], stim[k][48], stim[k][40], stim[k][39:32], stim[k][31:0]};
            rst_n = !stim[k][49];
            #4;
            if (re) $fwrite(fd, "R %08x\n", rdata);
            #1 clk = 1;
            #1;
            $fwrite(fd, "%06x %06x %02x", pin_out, pin_oe, irq);
            $fwrite(fd, " %02x %08x %08x %08x %02x %08x %02x %08x %08x %02x %0d %0d",
                dut.g_sm[0].u.pc, dut.g_sm[0].u.x, dut.g_sm[0].u.y, dut.g_sm[0].u.isr, dut.g_sm[0].u.isr_cnt,
                dut.g_sm[0].u.osr, dut.g_sm[0].u.osr_cnt, dut.g_sm[0].u.crc, dut.g_sm[0].u.crc_q, dut.g_sm[0].u.delay,
                dut.g_sm[0].u.tx_level, dut.g_sm[0].u.rx_level);
            $fwrite(fd, " %02x %08x %08x %08x %02x %08x %02x %08x %08x %02x %0d %0d\n",
                dut.g_sm[1].u.pc, dut.g_sm[1].u.x, dut.g_sm[1].u.y, dut.g_sm[1].u.isr, dut.g_sm[1].u.isr_cnt,
                dut.g_sm[1].u.osr, dut.g_sm[1].u.osr_cnt, dut.g_sm[1].u.crc, dut.g_sm[1].u.crc_q, dut.g_sm[1].u.delay,
                dut.g_sm[1].u.tx_level, dut.g_sm[1].u.rx_level);
            #4 clk = 0;
        end
        $fclose(fd);
        $finish;
    end
endmodule
