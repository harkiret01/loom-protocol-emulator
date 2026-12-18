// Loom core: instruction memory, two state machines, pin and IRQ logic, host register bus.
//
// Host bus (one access per clock; writes take effect at the clock edge):
//   0x00-0x1F  instruction memory (16 bit)
//   0x20+0x10*n state machine n:
//      +0 CTRL (w: bit0 enable, bit1 restart)   +1 CLKDIV   +2 PINCTRL   +3 EXECCTRL
//      +4 SHIFTCTRL  +5 CRC_POLY  (+6 reserved)  +7 MATCH_MASK  +8 MATCH_VALUE
//      +9 TX FIFO (w: push)   +10 RX FIFO (r, re pops)   +11 STATUS (r: rx_level<<4 | tx_level)
//   0x40 PIN_OUT (w)   0x41 PIN_OE (w)   0x42 IRQ (r; w: clear bits written as 1)   0x43 LEVEL (r)
//   0x44 GO (w: bit n = enable state machine n; starts several in the same cycle)
`default_nettype none
module loom_core #(parameter N_SM = 2) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        we,
    input  wire        re,
    input  wire [7:0]  addr,
    input  wire [31:0] wdata,
    output reg  [31:0] rdata,
    input  wire [23:0] pin_ext,        // pad levels (a uio pad includes the chip's own drive)
    output reg  [23:0] pin_out,
    output reg  [23:0] pin_oe,
    output wire [23:0] level,
    output reg  [7:0]  irq
);
    // Two-flop synchronizer on every input pad (docs/ISA.md, "Input synchronization"). The pads
    // are asynchronous to clk, so a level driven from outside reaches the state machines and the
    // host two clocks after it appears; a pin the chip drives itself is seen at once. The flops
    // have no reset: they only ever hold sampled pad levels.
    reg [23:0] ext_s1, ext_s2;
    always @(posedge clk) begin
        ext_s1 <= pin_ext;
        ext_s2 <= ext_s1;
    end

    // pins as the state machines see them
    genvar p;
    generate for (p = 0; p < 24; p = p + 1) begin : g_lv
        if (p < 8)       assign level[p] = ext_s2[p];                               // ui_in
        else if (p < 16) assign level[p] = pin_out[p];                              // uo_out
        else             assign level[p] = pin_oe[p] ? pin_out[p] : ext_s2[p];      // uio
    end endgenerate

    reg [15:0] imem [0:31];

    // per-SM configuration
    reg        en      [0:N_SM-1];
    reg        rst_req [0:N_SM-1];
    reg [15:0] clkdiv  [0:N_SM-1];
    reg [29:0] pinctrl [0:N_SM-1];
    reg [24:0] execctrl[0:N_SM-1];
    reg [28:0] shiftctrl[0:N_SM-1];
    reg [31:0] crcpoly [0:N_SM-1];
    reg [23:0] mmask   [0:N_SM-1];
    reg [23:0] mval    [0:N_SM-1];

    wire [4:0]  pc     [0:N_SM-1];
    // Instruction fetch is registered: instr_r[s] always holds imem[pc[s]]. It is loaded from the
    // address the PC moves to (or with a host write to that address), so the 32:1 imem read is
    // not on the path from the PC through decode into the shifter. Behaviour is unchanged.
    reg  [15:0] instr_r [0:N_SM-1];
    wire        fetch  [0:N_SM-1];
    wire [4:0]  fetch_pc [0:N_SM-1];
    wire        imem_we = we && addr < 8'h20;
    wire [23:0] om [0:N_SM-1], ov [0:N_SM-1], em [0:N_SM-1], ev [0:N_SM-1];
    wire [7:0]  iset [0:N_SM-1], iclr [0:N_SM-1];
    wire [31:0] rx_rdata [0:N_SM-1];
    wire [2:0]  txl [0:N_SM-1], rxl [0:N_SM-1];

    wire [3:0] sel = addr[7:4] - 4'd2;   // state machine for addresses 0x20..
    wire [3:0] reg_ = addr[3:0];
    wire       sm_space = addr >= 8'h20 && addr < 8'h20 + 16 * N_SM;

    genvar s;
    generate for (s = 0; s < N_SM; s = s + 1) begin : g_sm
        wire [31:0] x, y, isr, osr, crc;
        wire [5:0]  isr_cnt, osr_cnt;
        wire [4:0]  delay;
        loom_sm u (
            .clk(clk), .rst_n(rst_n), .enable(en[s]), .restart(rst_req[s]),
            .clkdiv(clkdiv[s]), .pinctrl(pinctrl[s]), .execctrl(execctrl[s]), .shiftctrl(shiftctrl[s]),
            .crc_poly(crcpoly[s]), .match_mask(mmask[s]), .match_value(mval[s]),
            .pc_o(pc[s]), .fetch(fetch[s]), .fetch_pc(fetch_pc[s]), .instr(instr_r[s]), .level(level), .irq(irq),
            .out_mask(om[s]), .out_val(ov[s]), .oe_mask(em[s]), .oe_val(ev[s]),
            .irq_set(iset[s]), .irq_clr(iclr[s]),
            .host_push(we && sm_space && sel == s && reg_ == 4'd9), .host_wdata(wdata),
            .host_pop(re && sm_space && sel == s && reg_ == 4'd10), .host_rdata(rx_rdata[s]),
            .tx_level(txl[s]), .rx_level(rxl[s]),
            .x(x), .y(y), .isr(isr), .osr(osr), .crc(crc), .isr_cnt(isr_cnt), .osr_cnt(osr_cnt), .delay(delay));

        // where the PC is next clock; reset holds it at 0
        wire [4:0]  pc_d   = !rst_n ? 5'd0 : fetch[s] ? fetch_pc[s] : pc[s];
        wire [15:0] fresh  = imem[!rst_n ? 5'd0 : fetch_pc[s]];
        always @(posedge clk)
            instr_r[s] <= (imem_we && rst_n && addr[4:0] == pc_d) ? wdata[15:0]
                        : (fetch[s] || !rst_n) ? fresh : instr_r[s];
`ifdef LOOM_SIM_CHECKS
        always @(posedge clk)
            if (rst_n && instr_r[s] !== imem[pc[s]]) begin
                $display("LOOM_SIM_CHECKS: sm%0d instr_r %h != imem[%0d] %h at %0t", s, instr_r[s], pc[s], imem[pc[s]], $time);
                $fatal;
            end
`endif
    end endgenerate

    // pin latches and IRQ flags: later state machines win, sets win over clears
    integer i;
    reg [23:0] n_out, n_oe;
    reg [7:0]  n_set, n_clr;
    always @(*) begin
        n_out = pin_out; n_oe = pin_oe; n_set = 0; n_clr = 0;
        for (i = 0; i < N_SM; i = i + 1) begin
            n_out = (n_out & ~om[i]) | (ov[i] & om[i]);
            n_oe  = (n_oe  & ~em[i]) | (ev[i] & em[i]);
            n_set = n_set | iset[i];
            n_clr = n_clr | iclr[i];
        end
    end

    integer j;   // separate loop variable for the clocked block
    always @(posedge clk) begin
        if (!rst_n) begin
            pin_out <= 0; pin_oe <= 0; irq <= 0;
            for (j = 0; j < N_SM; j = j + 1) begin
                en[j] <= 0; rst_req[j] <= 0; clkdiv[j] <= 1; pinctrl[j] <= 0; execctrl[j] <= 25'h0007C00;
                shiftctrl[j] <= 29'h0008203; crcpoly[j] <= 0; mmask[j] <= 0; mval[j] <= 0;
            end
        end else begin
            pin_out <= n_out;
            pin_oe  <= n_oe;
            irq     <= (irq & ~n_clr) | n_set;
            for (j = 0; j < N_SM; j = j + 1) rst_req[j] <= 0;
            if (we) begin
                if (addr < 8'h20) imem[addr[4:0]] <= wdata[15:0];
                else if (sm_space) begin
                    case (reg_)
                        4'd0: begin en[sel] <= wdata[0]; rst_req[sel] <= wdata[1]; end
                        4'd1: clkdiv[sel]    <= wdata[15:0];
                        4'd2: pinctrl[sel]   <= wdata[29:0];
                        4'd3: execctrl[sel]  <= wdata[24:0];
                        4'd4: shiftctrl[sel] <= wdata[28:0];
                        4'd5: crcpoly[sel]   <= wdata;
                        4'd7: mmask[sel]     <= wdata[23:0];
                        4'd8: mval[sel]      <= wdata[23:0];
                        default: ;
                    endcase
                end
                else if (addr == 8'h40) pin_out <= wdata[23:0];
                else if (addr == 8'h41) pin_oe  <= wdata[23:0];
                else if (addr == 8'h42) irq     <= ((irq & ~n_clr) | n_set) & ~wdata[7:0];
                else if (addr == 8'h44) for (j = 0; j < N_SM; j = j + 1) en[j] <= wdata[j];
            end
        end
    end

    always @(*) begin
        rdata = 0;
        if (sm_space && reg_ == 4'd10) rdata = rx_rdata[sel];
        else if (sm_space && reg_ == 4'd11) rdata = {24'd0, 1'b0, rxl[sel], 1'b0, txl[sel]};
        else if (addr == 8'h42) rdata = {24'd0, irq};
        else if (addr == 8'h43) rdata = {8'd0, level};
    end
endmodule
`default_nettype wire
