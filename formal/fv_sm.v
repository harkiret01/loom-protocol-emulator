// Formal harness: one state machine with a constant but arbitrary configuration and completely
// free instruction words, pin levels, IRQ flags and host FIFO traffic.
module fv_sm (input wire clk);
    (* anyconst *) reg [15:0] clkdiv;
    (* anyconst *) reg [29:0] pinctrl;
    (* anyconst *) reg [23:0] execctrl;
    (* anyconst *) reg [28:0] shiftctrl;
    (* anyconst *) reg [31:0] crc_poly;
    (* anyconst *) reg [23:0] match_mask, match_value;
    (* anyseq *) reg        enable, host_push, host_pop;
    (* anyseq *) reg [31:0] host_wdata;
    (* anyseq *) reg [15:0] instr;
    (* anyseq *) reg [23:0] level;
    (* anyseq *) reg [7:0]  irq;
    reg rst_n = 1'b0;
    always @(posedge clk) rst_n <= 1'b1;
    wire [4:0] pc;
    wire [23:0] om, ov, em, ev;
    wire [7:0] iset, iclr;
    wire [31:0] rdata, x, y, isr, osr, crc;
    wire [5:0] isr_cnt, osr_cnt;
    wire [4:0] delay;
    wire [2:0] txl, rxl;
    loom_sm u (.clk(clk), .rst_n(rst_n), .enable(enable), .restart(1'b0), .clkdiv(clkdiv), .pinctrl(pinctrl),
               .execctrl(execctrl), .shiftctrl(shiftctrl), .crc_poly(crc_poly),
               .match_mask(match_mask), .match_value(match_value), .pc_o(pc), .instr(instr), .level(level),
               .irq(irq), .out_mask(om), .out_val(ov), .oe_mask(em), .oe_val(ev), .irq_set(iset), .irq_clr(iclr),
               .host_push(host_push), .host_wdata(host_wdata), .host_pop(host_pop), .host_rdata(rdata),
               .tx_level(txl), .rx_level(rxl), .x(x), .y(y), .isr(isr), .osr(osr), .crc(crc),
               .isr_cnt(isr_cnt), .osr_cnt(osr_cnt), .delay(delay));
endmodule
