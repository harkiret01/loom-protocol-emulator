// One Loom state machine. Behaviour is defined by loom/model.py (see docs/ISA.md);
// tb/compare.py checks this RTL against the model cycle by cycle.
`default_nettype none
module loom_sm (
    input  wire        clk,
    input  wire        rst_n,
    // control and configuration (written by the host)
    input  wire        enable,
    input  wire        restart,          // one-cycle pulse: reset state, clear FIFOs, PC <- start_pc
    input  wire [15:0] clkdiv,
    input  wire [29:0] pinctrl,
    input  wire [23:0] execctrl,
    input  wire [28:0] shiftctrl,
    input  wire [31:0] crc_poly,
    input  wire [31:0] crc_init,
    input  wire [23:0] match_mask,
    input  wire [23:0] match_value,
    // instruction memory (read combinationally at pc)
    output wire [4:0]  pc_o,
    input  wire [15:0] instr,
    // pins and IRQ flags, as they were at the start of the cycle
    input  wire [23:0] level,
    input  wire [7:0]  irq,
    // requested pin writes this cycle (side-set first, then the instruction)
    output reg  [23:0] out_mask, out_val, oe_mask, oe_val,
    output reg  [7:0]  irq_set, irq_clr,
    // host side of the FIFOs
    input  wire        host_push,
    input  wire [31:0] host_wdata,
    input  wire        host_pop,
    output wire [31:0] host_rdata,
    output wire [2:0]  tx_level, rx_level,
    // state, for the comparison testbench
    output reg  [31:0] x, y, isr, osr, crc,
    output reg  [5:0]  isr_cnt, osr_cnt,
    output reg  [4:0]  delay
);
    // ---------------------------------------------------------------- configuration fields
    wire [4:0] out_base = pinctrl[4:0],   out_count = pinctrl[9:5];
    wire [4:0] set_base = pinctrl[14:10], set_count = pinctrl[19:15];
    wire [4:0] in_base  = pinctrl[24:20], ss_base   = pinctrl[29:25];
    wire [4:0] jmp_pin = execctrl[4:0], wrap_target = execctrl[9:5], wrap = execctrl[14:10];
    wire [1:0] ss_bits = execctrl[16:15];
    wire       ss_opt = execctrl[17], ss_pindirs = execctrl[18];
    wire [4:0] start_pc = execctrl[23:19];
    wire       out_right = shiftctrl[0], in_right = shiftctrl[1];
    wire       autopull = shiftctrl[2], autopush = shiftctrl[3];
    wire [5:0] pull_th = shiftctrl[9:4], push_th = shiftctrl[15:10];
    wire       crc_reflect = shiftctrl[16], crc_tap_in = shiftctrl[17];
    wire [5:0] crc_width = shiftctrl[23:18];
    wire       nrzi_out = shiftctrl[24], nrzi_in = shiftctrl[25];
    wire [2:0] stuff_n = shiftctrl[28:26];

    // ---------------------------------------------------------------- FIFOs
    reg  tx_pop, rx_push;
    reg  [31:0] rx_wdata;
    wire [31:0] tx_rdata;
    wire tx_empty, tx_full, rx_empty, rx_full;
    loom_fifo txf (.clk(clk), .clear(restart || !rst_n), .push(host_push), .wdata(host_wdata),
                   .pop(tx_pop), .rdata(tx_rdata), .level(tx_level), .empty(tx_empty), .full(tx_full));
    loom_fifo rxf (.clk(clk), .clear(restart || !rst_n), .push(rx_push), .wdata(rx_wdata),
                   .pop(host_pop), .rdata(host_rdata), .level(rx_level), .empty(rx_empty), .full(rx_full));

    // ---------------------------------------------------------------- state
    reg [4:0]  pc;
    reg [15:0] div_cnt;
    reg        crc_on, irq_wait;
    reg        tx_line, rx_prev;      // line coder state
    reg [2:0]  tx_ones, rx_ones;
    assign pc_o = pc;

    // ---------------------------------------------------------------- helpers
    function [5:0] wrapped;                 // (a + b) mod 24, for a, b < 32
        input [5:0] s;
        wrapped = s >= 6'd48 ? s - 6'd48 : s >= 6'd24 ? s - 6'd24 : s;
    endfunction

    function [31:0] read_pins;              // bit i = pin (base + i) mod 24
        input [23:0] lv;
        input [4:0]  base;
        integer i;
        begin
            for (i = 0; i < 32; i = i + 1)
                read_pins[i] = lv[wrapped(base + i)];
        end
    endfunction

    function [47:0] pin_write;              // {mask, value} for `count` bits of data at base
        input [4:0]  base;
        input [5:0]  count;
        input [31:0] data;
        integer p;
        reg [5:0] off;
        begin
            pin_write = 48'd0;
            for (p = 0; p < 24; p = p + 1) begin
                off = (p >= base) ? p - base : p + 24 - base;
                if (off < count) begin
                    pin_write[24 + p] = 1'b1;
                    pin_write[p]      = data[off];
                end
            end
        end
    endfunction

    function [31:0] crc_feed;               // shift n bits of data through the CRC
        input [31:0] c;
        input [31:0] data;
        input [3:0]  n;             // 1..8
        input        lsb_first;
        input        reflect;
        input [5:0]  w;
        input [31:0] poly;
        integer i;
        reg b, fb;
        reg [31:0] m;
        begin
            m = (w >= 6'd32) ? 32'hFFFF_FFFF : ((32'd1 << w) - 1);
            crc_feed = c;
            for (i = 0; i < 8; i = i + 1)
                if (i < n) begin
                    b = lsb_first ? data[i] : data[n[2:0] - 1 - i];
                    if (reflect) begin
                        fb = crc_feed[0] ^ b;
                        crc_feed = (crc_feed >> 1) ^ (fb ? poly : 32'd0);
                    end else begin
                        fb = crc_feed[w - 1] ^ b;
                        crc_feed = ((crc_feed << 1) & m) ^ (fb ? poly : 32'd0);
                    end
                    crc_feed = crc_feed & m;
                end
        end
    endfunction

    function [31:0] bitrev;
        input [31:0] v;
        integer i;
        for (i = 0; i < 32; i = i + 1) bitrev[i] = v[31 - i];
    endfunction

    function [31:0] low_bits;               // mask of n low bits, n = 1..32
        input [5:0] n;
        low_bits = (n >= 6'd32) ? 32'hFFFF_FFFF : ((32'd1 << n) - 1);
    endfunction

    // ---------------------------------------------------------------- one instruction cycle
    wire [15:0] div_eff = (clkdiv == 16'd0) ? 16'd1 : clkdiv;
    wire        tick  = enable && (div_cnt + 16'd1 >= div_eff);
    wire        issue = tick && (delay == 5'd0);

    wire [2:0] op  = instr[15:13];
    wire [4:0] fld = instr[12:8];
    wire [7:0] arg = instr[7:0];
    wire [2:0] ssw = ss_bits + ss_opt;
    wire [4:0] dly_val = fld & ((5'd1 << (5 - ssw)) - 1);
    wire [4:0] ss_raw  = fld >> (5 - ssw);
    wire       ss_en   = (ss_bits != 0) && (!ss_opt || ss_raw[ss_bits]);
    wire [4:0] ss_val  = ss_raw & ((5'd1 << ss_bits) - 1);
    wire [5:0] cnt     = (arg[4:0] == 5'd0) ? 6'd32 : {1'b0, arg[4:0]};
    wire [31:0] pins_in = read_pins(level, in_base);

    reg        done, jumped, refilled;
    reg [4:0]  n_pc;
    reg [31:0] n_x, n_y, n_isr, n_osr, n_crc;
    reg [5:0]  n_isr_cnt, n_osr_cnt;
    reg        n_crc_on, n_irq_wait;
    reg        n_tx_line, n_rx_prev, coded, stuffed, cb;
    reg [2:0]  n_tx_ones, n_rx_ones;
    reg [31:0] data, v;
    reg [47:0] pw;
    reg        take;
    reg        wr_en, wr_dirs, crc_go, crc_lsb;
    reg [4:0]  wr_base;
    reg [5:0]  wr_cnt;
    reg [31:0] wr_data;
    reg [47:0] pw2;

    always @(*) begin
        done = 1'b1; jumped = 1'b0; refilled = 1'b0;
        n_pc = pc; n_x = x; n_y = y; n_isr = isr; n_osr = osr; n_crc = crc;
        n_isr_cnt = isr_cnt; n_osr_cnt = osr_cnt; n_crc_on = crc_on; n_irq_wait = irq_wait;
        n_tx_line = tx_line; n_rx_prev = rx_prev; n_tx_ones = tx_ones; n_rx_ones = rx_ones;
        coded = 0; stuffed = 0; cb = 0;
        out_mask = 0; out_val = 0; oe_mask = 0; oe_val = 0;
        irq_set = 0; irq_clr = 0;
        tx_pop = 0; rx_push = 0; rx_wdata = 0;
        data = 0; v = 0; pw = 0; pw2 = 0; take = 0;
        wr_en = 0; wr_dirs = 0; wr_base = 0; wr_cnt = 0; wr_data = 0; crc_go = 0; crc_lsb = 0;
        if (issue) begin
            // side-set, applied even if the instruction stalls
            if (ss_en) begin
                pw = pin_write(ss_base, {3'b0, ss_bits}, {27'd0, ss_val});
                if (ss_pindirs) begin oe_mask = pw[47:24]; oe_val = pw[23:0]; end
                else            begin out_mask = pw[47:24]; out_val = pw[23:0]; end
            end
            case (op)
            3'd0: begin // JMP
                case (arg[7:5])
                    3'd0: take = 1'b1;
                    3'd1: take = (x == 0);
                    3'd2: take = (x != 0);
                    3'd3: take = (y == 0);
                    3'd4: take = (y != 0);
                    3'd5: take = (x != y);
                    3'd6: take = level[jmp_pin];
                    3'd7: take = (osr_cnt < pull_th);
                endcase
                if (arg[7:5] == 3'd2) n_x = x - 1;
                if (arg[7:5] == 3'd4) n_y = y - 1;
                if (take) begin n_pc = arg[4:0]; jumped = 1'b1; end
            end
            3'd1: begin // WAIT
                case (arg[6:5])
                    2'd0: done = ((arg[4:0] < 24) ? level[arg[4:0]] : 1'b0) == arg[7];
                    2'd1: done = level[wrapped(in_base + arg[4:0])] == arg[7];
                    2'd2: begin
                        done = irq[arg[2:0]] == arg[7];
                        if (done && arg[7]) irq_clr[arg[2:0]] = 1'b1;
                    end
                    2'd3: done = ((pins_in[23:0] & match_mask) == (match_value & match_mask));
                endcase
            end
            3'd2: begin // IN
                coded   = (arg[7:5] == 3'd0) && (arg[4:0] == 5'd1) && (nrzi_in || stuff_n != 0);
                stuffed = coded && stuff_n != 0 && rx_ones >= stuff_n;
                if (coded) begin
                    if (!stuffed && autopush && (isr_cnt + 6'd1 >= push_th) && rx_full) done = 1'b0;
                    else begin
                        cb = nrzi_in ? (pins_in[0] == rx_prev) : pins_in[0];
                        n_rx_prev = pins_in[0];
                        if (stuffed) begin
                            n_rx_ones = 0; jumped = 1'b1;          // dropped; the instruction repeats
                        end else begin
                            n_rx_ones = cb ? rx_ones + 1'b1 : 3'd0;
                            data = {31'd0, cb};
                            if (crc_tap_in) begin crc_go = 1'b1; crc_lsb = 1'b1; end
                            n_isr = in_right ? {cb, isr[31:1]} : {isr[30:0], cb};
                            n_isr_cnt = (isr_cnt >= 6'd32) ? 6'd32 : isr_cnt + 1'b1;
                            if (autopush && n_isr_cnt >= push_th) begin
                                rx_push = 1'b1; rx_wdata = n_isr; n_isr = 0; n_isr_cnt = 0;
                            end
                        end
                    end
                end
                else if (autopush && (isr_cnt + cnt >= push_th) && rx_full) done = 1'b0;
                else begin
                    case (arg[7:5])
                        3'd0: data = pins_in;
                        3'd1: data = x;
                        3'd2: data = y;
                        3'd4: data = crc;
                        3'd6: data = isr;
                        3'd7: data = osr;
                        default: data = 0;
                    endcase
                    data = data & low_bits(cnt);
                    if (crc_tap_in) begin crc_go = 1'b1; crc_lsb = in_right; end
                    if (cnt == 6'd32) n_isr = data;
                    else if (in_right) n_isr = (isr >> cnt) | (data << (6'd32 - cnt));
                    else n_isr = (isr << cnt) | data;
                    n_isr_cnt = (isr_cnt + cnt > 32) ? 6'd32 : isr_cnt + cnt;
                    if (autopush && n_isr_cnt >= push_th) begin
                        rx_push = 1'b1; rx_wdata = n_isr; n_isr = 0; n_isr_cnt = 0;
                    end
                end
            end
            3'd3: begin // OUT
                coded   = (arg[7:5] == 3'd0) && (arg[4:0] == 5'd1) && (nrzi_out || stuff_n != 0);
                stuffed = coded && stuff_n != 0 && tx_ones >= stuff_n;
                v = osr;
                if (stuffed) begin                          // stuffed 0: no data used, the instruction repeats
                    n_tx_ones = 0;
                    cb = nrzi_out ? !tx_line : 1'b0;
                    n_tx_line = cb;
                    wr_en = (out_count != 0); wr_base = out_base; wr_cnt = 6'd1; wr_data = {31'd0, cb};
                    jumped = 1'b1;
                end else begin
                n_osr_cnt = osr_cnt;
                if (autopull && osr_cnt >= pull_th) begin
                    if (tx_empty) done = 1'b0;
                    else begin tx_pop = 1'b1; refilled = 1'b1; v = tx_rdata; n_osr_cnt = 0; end
                end
                if (done) begin
                    if (out_right) begin
                        data  = v & low_bits(cnt);
                        n_osr = (cnt == 6'd32) ? 32'd0 : v >> cnt;
                    end else begin
                        data  = (v >> (6'd32 - cnt)) & low_bits(cnt);
                        n_osr = (cnt == 6'd32) ? 32'd0 : v << cnt;
                    end
                    n_osr_cnt = (n_osr_cnt + cnt > 32) ? 6'd32 : n_osr_cnt + cnt;
                    if (!crc_tap_in) begin crc_go = 1'b1; crc_lsb = out_right; end
                    case (arg[7:5])
                        3'd0: if (coded) begin
                            n_tx_ones = data[0] ? tx_ones + 1'b1 : 3'd0;
                            cb = nrzi_out ? (data[0] ? tx_line : !tx_line) : data[0];
                            n_tx_line = cb;
                            wr_en = (out_count != 0); wr_base = out_base; wr_cnt = 6'd1; wr_data = {31'd0, cb};
                        end else begin
                            wr_en = 1'b1; wr_base = out_base; wr_data = data;
                            wr_cnt = (cnt < out_count) ? cnt : {1'b0, out_count};
                        end
                        3'd1: n_x = data;
                        3'd2: n_y = data;
                        3'd4: begin
                            wr_en = 1'b1; wr_dirs = 1'b1; wr_base = out_base; wr_data = data;
                            wr_cnt = (cnt < out_count) ? cnt : {1'b0, out_count};
                        end
                        3'd5: begin n_pc = data[4:0]; jumped = 1'b1; end
                        3'd6: begin n_isr = data; n_isr_cnt = cnt; end
                        default: ;
                    endcase
                    if (autopull && n_osr_cnt >= pull_th && !tx_empty && !refilled) begin
                        tx_pop = 1'b1; n_osr = tx_rdata; n_osr_cnt = 0;   // background refill
                    end
                end
                end
            end
            3'd4: begin // PUSH / PULL
                if (!arg[7]) begin
                    if (arg[6] && isr_cnt < push_th) ;
                    else if (rx_full) begin
                        if (arg[5]) done = 1'b0;
                        else begin n_isr = 0; n_isr_cnt = 0; end
                    end else begin
                        rx_push = 1'b1; rx_wdata = isr; n_isr = 0; n_isr_cnt = 0;
                    end
                end else begin
                    if (arg[6] && osr_cnt < pull_th) ;
                    else if (tx_empty) begin
                        if (arg[5]) done = 1'b0;
                        else begin n_osr = x; n_osr_cnt = 0; end
                    end else begin
                        tx_pop = 1'b1; n_osr = tx_rdata; n_osr_cnt = 0;
                    end
                end
            end
            3'd5: begin // MOV
                case (arg[2:0])
                    3'd0: v = pins_in;
                    3'd1: v = x;
                    3'd2: v = y;
                    3'd3: v = 0;
                    3'd4: v = crc;
                    3'd5: v = {24'd0, 1'b0, rx_level, 1'b0, tx_level};
                    3'd6: v = isr;
                    3'd7: v = osr;
                endcase
                if (arg[4:3] == 2'd1) v = ~v;
                else if (arg[4:3] == 2'd2) v = bitrev(v);
                case (arg[7:5])
                    3'd0: begin
                        wr_en = 1'b1; wr_base = out_base; wr_cnt = {1'b0, out_count}; wr_data = v;
                    end
                    3'd1: n_x = v;
                    3'd2: n_y = v;
                    3'd3: begin
                        wr_en = 1'b1; wr_dirs = 1'b1; wr_base = out_base; wr_cnt = {1'b0, out_count}; wr_data = v;
                    end
                    3'd5: begin n_pc = v[4:0]; jumped = 1'b1; end
                    3'd6: begin n_isr = v; n_isr_cnt = 0; end
                    3'd7: begin n_osr = v; n_osr_cnt = 0; end
                    default: ;
                endcase
            end
            3'd6: begin // IRQ
                if (arg[6]) irq_clr[arg[2:0]] = 1'b1;
                else if (arg[5]) begin
                    if (!irq_wait) begin irq_set[arg[2:0]] = 1'b1; n_irq_wait = 1'b1; done = 1'b0; end
                    else if (irq[arg[2:0]]) done = 1'b0;
                    else n_irq_wait = 1'b0;
                end else irq_set[arg[2:0]] = 1'b1;
            end
            3'd7: begin // SET
                case (arg[7:5])
                    3'd0: begin
                        wr_en = 1'b1; wr_base = set_base; wr_cnt = {1'b0, set_count}; wr_data = {27'd0, arg[4:0]};
                    end
                    3'd1: n_x = {27'd0, arg[4:0]};
                    3'd2: n_y = {27'd0, arg[4:0]};
                    3'd3: begin
                        if (!arg[1]) n_crc = crc_init;
                        n_crc_on = arg[0];
                    end
                    3'd4: begin
                        wr_en = 1'b1; wr_dirs = 1'b1; wr_base = set_base; wr_cnt = {1'b0, set_count}; wr_data = {27'd0, arg[4:0]};
                    end
                    default: ;
                endcase
            end
            endcase
            // the one pin write an instruction can make, on top of side-set
            if (wr_en) begin
                pw2 = pin_write(wr_base, wr_cnt, wr_data);
                if (wr_dirs) begin oe_mask = oe_mask | pw2[47:24]; oe_val = (oe_val & ~pw2[47:24]) | pw2[23:0]; end
                else begin out_mask = out_mask | pw2[47:24]; out_val = (out_val & ~pw2[47:24]) | pw2[23:0]; end
            end
            // the CRC unit takes shifts of 1-8 bits
            if (crc_go && crc_on && crc_width != 0 && cnt <= 6'd8)
                n_crc = crc_feed(crc, data, cnt[3:0], crc_lsb, crc_reflect, crc_width, crc_poly);
            if (done && !jumped)
                n_pc = (pc == wrap) ? wrap_target : pc + 1'b1;
        end
    end

    // ---------------------------------------------------------------- registers
    always @(posedge clk) begin
        if (!rst_n || restart) begin
            pc <= start_pc; x <= 0; y <= 0; isr <= 0; osr <= 0; isr_cnt <= 0; osr_cnt <= 6'd32;
            crc <= crc_init; crc_on <= 1'b0; delay <= 0; div_cnt <= 0; irq_wait <= 1'b0;
            tx_line <= 1'b1; rx_prev <= 1'b1; tx_ones <= 0; rx_ones <= 0;
        end else if (enable) begin
            div_cnt <= tick ? 16'd0 : div_cnt + 16'd1;
            if (tick) begin
                if (delay != 0) delay <= delay - 1'b1;
                else begin
                    // stalled instructions still update what they changed (e.g. irq wait flag)
                    pc <= n_pc; x <= n_x; y <= n_y; isr <= n_isr; osr <= n_osr;
                    isr_cnt <= n_isr_cnt; osr_cnt <= n_osr_cnt; crc <= n_crc;
                    crc_on <= n_crc_on; irq_wait <= n_irq_wait;
                    tx_line <= n_tx_line; rx_prev <= n_rx_prev; tx_ones <= n_tx_ones; rx_ones <= n_rx_ones;
                    if (done) delay <= dly_val;
                end
            end
        end
    end
endmodule
`default_nettype wire
