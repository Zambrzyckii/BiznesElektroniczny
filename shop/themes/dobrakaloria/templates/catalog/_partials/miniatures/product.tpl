{extends file='parent:catalog/_partials/miniatures/product.tpl'}

{block name='product_price_and_shipping'}
  {$smarty.block.parent}
  {if $product.show_price && $product.has_discount}
    <p class="product-lowest-price">Najniższa cena z 30 dni przed obniżką: {$product.regular_price}</p>
  {/if}
{/block}
